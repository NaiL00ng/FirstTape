// Shared by the Cloudflare checker and the delivery gate on the Actions runner.
export const markets = {
  us: { workflow: "daily_brief.yml", zone: "America/New_York", utc: "12:17", cron: "47 12 * * MON-FRI" },
  cn: { workflow: "daily_brief_cn.yml", zone: "Asia/Shanghai", utc: "01:23", cron: "53 1 * * MON-FRI" },
  weekly: { workflow: "weekly_digest.yml", zone: "America/New_York", utc: "21:17", cron: "47 21 * * SUN" },
};

const dateFormats = new Map();
export function editionDate(market, instant) {
  if (!dateFormats.has(market)) dateFormats.set(market, new Intl.DateTimeFormat("en-CA", {
    timeZone: markets[market].zone, year: "numeric", month: "2-digit", day: "2-digit",
  }));
  return dateFormats.get(market).format(new Date(instant));
}

export function startTime(market, day) {
  // UTC slots fall on the same calendar date in their respective markets.
  return Date.parse(day + "T" + markets[market].utc + ":00Z");
}

function scheduledWeekday(market, weekday) {
  return market === "weekly" ? weekday === 0 : weekday >= 1 && weekday <= 5;
}

export function inWindow(market, day, now) {
  const start = startTime(market, day);
  const weekday = new Date(start).getUTCDay();
  return scheduledWeekday(market, weekday) && now >= start && now < start + 7200000 &&
    editionDate(market, now) === day;
}

// GitHub exposes creation time, not the original fire time. Anchor a delayed
// schedule to the last due slot, never a future slot or the runner's start.
export function scheduledDay(market, created) {
  const stamp = new Date(created).getTime();
  const slot = new Date(startTime(market, editionDate(market, stamp)));
  if (!Number.isFinite(slot.getTime())) throw Error("Invalid schedule for " + market);
  if (slot.getTime() > stamp) slot.setUTCDate(slot.getUTCDate() - 1);
  while (!scheduledWeekday(market, slot.getUTCDay())) slot.setUTCDate(slot.getUTCDate() - 1);
  return editionDate(market, slot);
}

// An undated manual digest uses the latest local Sunday, even before Sunday's slot.
export function manualDay(market, created) {
  const local = editionDate(market, created);
  if (market !== "weekly") return local;
  const sunday = new Date(local + "T00:00:00Z");
  sunday.setUTCDate(sunday.getUTCDate() - sunday.getUTCDay());
  return sunday.toISOString().slice(0, 10);
}

export const githubTimeout = 15_000;

export function github(repo, token, request = fetch) {
  if (!/^[\w.-]+\/[\w.-]+$/.test(repo || "") || !token) throw Error("Missing GitHub settings");
  return async (path, data) => {
    const response = await request("https://api.github.com/repos/" + repo + path, {
      method: data === undefined ? "GET" : "POST",
      headers: { Authorization: "Bearer " + token, Accept: "application/vnd.github+json",
        "User-Agent": "firsttape-watchdog", "X-GitHub-Api-Version": "2022-11-28",
        "Content-Type": "application/json" },
      body: data === undefined ? undefined : JSON.stringify(data),
      redirect: "error", signal: AbortSignal.timeout(githubTimeout),
    });
    if (!response.ok) throw Error("GitHub " + response.status + " on " + path.split("?")[0]);
    return response.status === 204 ? null : response.json();
  };
}

async function* list(api, path, field) {
  // Multiple pages are uncommon. An incomplete listing must never authorize a send.
  let total;
  const seen = new Set();
  for (let page = 1; page <= 10; page++) {
    const sep = path.includes("?") ? "&" : "?";
    const payload = await api(path + sep + "per_page=100&page=" + page);
    const rows = payload?.[field];
    total ??= payload?.total_count;
    if (!Array.isArray(rows) || !Number.isSafeInteger(total) || total < 0 || payload.total_count !== total ||
        rows.length !== Math.min(100, total - (page - 1) * 100)) throw Error("Invalid " + field);
    if (total > 100) {
      for (const row of rows) {
        if (!Number.isSafeInteger(row?.id) || row.id < 1 || seen.has(row.id)) throw Error("Unstable " + field);
        seen.add(row.id);
      }
    }
    yield* rows;
    if (page * 100 >= total) return;
  }
  throw Error("Too many pages of " + field);
}

export function marker(market, day, stage) {
  return "delivery-" + market + "-" + day + "-" + stage;
}

export async function markerRun(api, name, ignore = null) {
  let owner = null;
  for await (const artifact of list(api, "/actions/artifacts?name=" + name, "artifacts")) {
    const run = artifact.workflow_run;
    if (artifact.name !== name) throw Error("Unexpected delivery artifact name");
    if (!run?.head_branch || !Number.isSafeInteger(run.id) || run.id <= 0 ||
        !run.repository_id || !run.head_repository_id)
      throw Error("Cannot verify delivery artifact origin");
    if (run.head_branch !== "main" || run.head_repository_id !== run.repository_id) continue;
    // Expiration destroys evidence, not the possibility that mail was delivered.
    // Check even a duplicate or the reservation superseded by a late notice.
    const expiry = artifact.expires_at === undefined ? Infinity : Date.parse(artifact.expires_at);
    if (artifact.expired === true || !(expiry > Date.now()))
      throw Error("Expired delivery marker or invalid expires_at: " + name + " (GitHub run " + run.id + ")");
    if (run.id !== ignore) owner ??= run.id;
  }
  return owner;
}

const result = (state, run) => ({ state, run });

// An old, unnamed manual run could be a preview. Its successful history-save step
// is positive evidence of a real delivery, including when upgrading mid-edition.
async function legacyRun(api, run) {
  if (run.status !== "completed") return "running";
  let preview = false;
  for await (const job of list(api, "/actions/runs/" + run.id + "/jobs?filter=all", "jobs")) {
    const saved = job.steps?.find(s => s.name === "保存本次已推送链接");
    if (saved?.conclusion === "success") return "sent";
    if (saved?.conclusion === "skipped" &&
        job.steps?.some(s => s.name === "生成早报" && s.conclusion === "success")) preview = true;
  }
  return preview && run.event === "workflow_dispatch" && run.conclusion === "success" ? "preview" : "uncertain";
}

const dailySteps = ["核对并预留本期投递", "生成早报", "发送超时简讯", "记录已确认投递", "保存本次已推送链接"];
export const weeklySteps = ["核对周报期次", "生成周报并编译 PDF", "复核周报投递", "上传周报投递预留",
               "发送周报邮件", "发送超时简讯", "记录已确认投递", "保存本次已推送链接"];

function stoppedBeforeReservation({ steps, conclusion }, market) {
  if (!Array.isArray(steps) || steps.some(s => !s?.name || s.status !== "completed" || !s.conclusion))
    return false;
  // Stable workflow step names are independent of pinned action SHAs.
  // Daily live jobs skip the test-mail input check.
  const weekly = market === "weekly";
  const precheck = !weekly && steps[1]?.name === "检查测试邮件参数";
  const expected = ["Set up job", ...(precheck ? ["检查测试邮件参数"] : []),
    "Checkout source", "Set up Python", "安装依赖并验证", "恢复已推送链接",
    ...(weekly ? weeklySteps : dailySteps)];
  if (expected.some((name,i) => steps[i]?.name !== name || steps[i].number !== i + 1 ||
      steps.filter(s => s.name === name).length !== 1)) return false;
  if (precheck && steps[1].conclusion !== "skipped") return false;

  // The weekly generator compiles a PDF before the reservation. Never exempt
  // an upload failure, a partial history or any evidence of a delivery step.
  const reserve = expected.indexOf(weekly ? "上传周报投递预留" : "核对并预留本期投递");
  const stopped = steps.findIndex((s,i) => !(precheck && i === 1) && s.conclusion !== "success");
  return stopped >= 0 && stopped < reserve && steps[stopped].conclusion === conclusion &&
    steps.slice(stopped + 1, expected.length).every(s => s.conclusion === "skipped");
}

// Each attempt must account for exactly one completed "brief" job, including reruns.
async function failedBeforeReservation(api, run, market) {
  const attempts = new Set();
  for await (const job of list(api, "/actions/runs/" + run.id + "/jobs?filter=all", "jobs")) {
    const attempt = job?.run_attempt;
    if (!Number.isSafeInteger(attempt) || attempt < 1 || attempt > run.run_attempt || attempts.has(attempt))
      return false;
    if (job.run_id !== run.id || job.name !== "brief" || job.status !== "completed" ||
        !["failure", "cancelled"].includes(job.conclusion) ||
        (attempt === run.run_attempt && job.conclusion !== run.conclusion) ||
        (run.head_sha && job.head_sha !== run.head_sha) ||
        !stoppedBeforeReservation(job, market))
      return false;
    attempts.add(attempt);
  }
  return attempts.size === run.run_attempt;
}

// A job gated off by the repository switch never reached its first step.
// Do not apply this exception to a rerun, a failed job or a manual dispatch.
export function disabledTick(run, market) {
  return run.event === "schedule" && run.run_attempt === 1 && run.status === "completed" &&
    run.conclusion === "skipped" && run.display_title === "brief-" + market + "-disabled";
}

export async function inspectEdition(api, market, day, ownRun = null, provenFailures = new Set()) {
  const sent = await markerRun(api, marker(market, day, "sent"));
  if (sent) return result("sent", sent);
  // A generation that expired before delivery can only have sent a notice.
  // Ignore that run's reservation, never another sender's.
  const lateAttempt = await markerRun(api, marker(market, day, "late-attempt"));
  const attempt = await markerRun(api, marker(market, day, "attempt"), lateAttempt);
  if (attempt) {
    const owner = await api("/actions/runs/" + attempt);
    return result(owner.status === "completed" || attempt === ownRun ? "uncertain" : "running", attempt);
  }
  const notice = await markerRun(api, marker(market, day, "late-sent"));
  if (ownRun === null && (notice || lateAttempt)) {
    if (notice) return result("notified", notice);
    const owner = await api("/actions/runs/" + lateAttempt);
    return result(owner.status === "completed" ? "uncertain" : "running", lateAttempt);
  }

  // A Shanghai or New York calendar day can straddle UTC midnight (including DST).
  const midnight = Date.parse(day + "T00:00:00Z");
  const iso = offset => new Date(midnight + offset * 86400000).toISOString();
  // A weekly run can be created at any point through the following Sunday.
  const range = encodeURIComponent(iso(-1) + ".." + iso(market === "weekly" ? 8 : 2));
  const path = "/actions/workflows/" + markets[market].workflow + "/runs?branch=main&created=" + range;
  const failures = [];
  for await (const run of list(api, path, "workflow_runs")) {
    if (!Number.isSafeInteger(run?.id) || run.id <= 0) return result("uncertain", null);
    if (disabledTick(run, market) || run.id === ownRun || run.id === lateAttempt || !["schedule", "workflow_dispatch"].includes(run.event) ||
        run.display_title === "brief-" + market + "-preview") continue;
    const backup = run.display_title === "brief-" + market + "-backup";
    const target = run.event === "schedule" || backup
      ? scheduledDay(market, run.created_at) : manualDay(market, run.created_at);
    if (target !== day) continue;
    if (backup || run.display_title === "brief-" + market + "-live") {
      // Main-branch live jobs are serialized. Other queued jobs must not block the
      // current lock holder. Every new sender is required to publish its attempt first.
      if (run.status !== "completed") {
        if (ownRun !== null) continue;
        return result("running", run.id);
      }
      if (notice || lateAttempt || !["failure", "cancelled"].includes(run.conclusion) ||
          !Number.isSafeInteger(run.run_attempt) || run.run_attempt < 1)
        return result("uncertain", run.id);
      failures.push(run);
    } else {
      const state = await legacyRun(api, run);
      if (state !== "preview") return result(state, run.id);
    }
  }
  // Defer jobs requests until no active run or marker can settle this check.
  for (const run of failures) {
    const key = [run.id, run.run_attempt, run.conclusion, run.head_sha].join(":");
    if (provenFailures.has(key)) continue;
    if (!(await failedBeforeReservation(api, run, market))) return result("uncertain", run.id);
    provenFailures.add(key);
  }
  return result("missing", null);
}
