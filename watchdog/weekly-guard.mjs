// Actions only. Do not grant the scheduled Worker an override for failed deliveries.
import { disabledTick, manualDay, marker, markets, scheduledDay, weeklySteps as split } from "./github.mjs";

const workflow = markets.weekly.workflow;

function requireProof(condition, reason) {
  if (!condition) throw Error("Weekly delivery blocked: " + reason);
}

// A recovery needs every owner, not just the first match. Refuse incomplete or changing pages.
async function all(api, path, field) {
  const rows = [], ids = new Set();
  let total;
  for (let page = 1; page <= 10; page++) {
    const result = await api(path + "&per_page=100&page=" + page);
    const batch = result?.[field];
    total ??= result?.total_count;
    requireProof(Number.isSafeInteger(total) && total >= 0 && total === result.total_count &&
      Array.isArray(batch) && batch.length === Math.min(100, total - rows.length), "incomplete " + field);
    for (const row of batch) {
      // One marker of each kind per owner. Any sent marker blocks delivery, even without a file ID.
      const identity = field === "artifacts" ? row?.workflow_run?.id : row?.id;
      requireProof(Number.isSafeInteger(identity) && identity > 0 && !ids.has(identity), "invalid " + field);
      ids.add(identity);
      rows.push(row);
    }
    if (rows.length === total) return rows;
  }
  throw Error("Too many pages of " + field);
}

function fromMain(run, current) {
  return run?.head_branch === "main" && run.path === ".github/workflows/" + workflow &&
    run.workflow_id && run.workflow_id === current.workflow_id &&
    run.repository?.id && run.repository.id === current.repository?.id &&
    run.head_repository?.id === run.repository.id;
}

function sameSteps(steps, names) {
  const start = steps.findIndex(s => s.name === names[0]);
  return start >= 0 && names.every((name, i) => steps[start + i]?.name === name &&
    steps[start + i].status === "completed" && steps.filter(s => s.name === name).length === 1);
}

async function stoppedBeforeMail(api, run, reservation) {
  if (run.status !== "completed" || !["failure", "cancelled"].includes(run.conclusion)) return false;
  const jobs = await all(api, "/actions/runs/" + run.id + "/jobs?filter=all", "jobs");
  if (!/^[a-f0-9]{40}$/.test(run.head_sha) || jobs.length !== run.run_attempt || !jobs.length ||
      new Set(jobs.map(j => j.run_attempt)).size !== jobs.length) return false;
  return jobs.every(job => {
    if (!Number.isSafeInteger(job.run_attempt) || job.run_attempt < 1 || job.run_attempt > run.run_attempt ||
        job.name !== "brief" || job.run_id !== run.id || job.head_sha !== run.head_sha ||
        job.status !== "completed" || !["failure", "cancelled"].includes(job.conclusion) ||
        !Array.isArray(job.steps)) return false;
    const outcome = name => job.steps.find(s => s.name === name)?.conclusion;
    const skipped = name => outcome(name) === "skipped";
    if (sameSteps(job.steps, split)) {
      if (!split.slice(4).every(skipped)) return false;
      // A failed upload can leave an artifact behind. It requires an explicit operator decision.
      return reservation ? outcome(split[3]) === "failure" : skipped(split[3]);
    }
    // Unknown or combined generation / SMTP steps cannot prove non-delivery.
    return false;
  });
}

export async function inspectWeekly(api, day, current, recovery, now) {
  async function marks(stage) {
    const name = marker("weekly", day, stage);
    const rows = await all(api, "/actions/artifacts?name=" + name, "artifacts");
    for (const a of rows) {
      const owner = a.workflow_run;
      requireProof(a.name === name && owner?.id && owner.head_branch === "main" &&
        owner.repository_id && owner.head_repository_id === owner.repository_id &&
        (!recovery || owner.repository_id === current.repository.id) &&
        (stage === "sent" || (Number.isSafeInteger(a.id) && a.id > 0)) &&
        a.expired !== true && (!a.expires_at || Date.parse(a.expires_at) > now), "unverified " + stage);
    }
    return rows;
  }

  const sent = await marks("sent");
  if (sent.length) return { state: "sent", run: sent[0].workflow_run.id };
  const attempts = await marks("attempt");
  const notices = await marks("late-attempt");
  const notified = await marks("late-sent");
  requireProof(notices.length <= 1 && notified.length <= 1, "ambiguous late notice");
  const late = notices[0]?.workflow_run.id;
  requireProof(!notified.length || notified[0].workflow_run.id === late, "missing late notice reservation");
  if (recovery) {
    requireProof(fromMain(current, current) && current.run_attempt === 1 && current.status === "in_progress" &&
      current.display_title === "brief-weekly-live" && current.id !== recovery, "invalid recovery caller");
    requireProof(!late && attempts.length === 1 && attempts[0].workflow_run.id === recovery &&
      attempts[0].expired === false && Date.parse(attempts[0].expires_at) > now, "no unique failed reservation");
  } else {
    const pending = attempts.find(a => a.workflow_run.id !== late);
    if (pending) return { state: "uncertain", run: pending.workflow_run.id };
  }

  const midnight = Date.parse(day + "T00:00:00Z");
  const iso = delta => new Date(midnight + delta * 86400000).toISOString();
  const range = encodeURIComponent(iso(-1) + ".." + iso(8));
  const runs = await all(api, "/actions/workflows/" + workflow + "/runs?branch=main&created=" + range, "workflow_runs");
  let verified = false;
  for (const run of runs) {
    if (disabledTick(run, "weekly") || run.id === current.id || run.id === late) continue;
    if (run.event === "workflow_dispatch" && run.display_title === "brief-weekly-preview") {
      requireProof(!recovery || run.status === "completed", "preview still active");
      continue;
    }
    const backup = run.display_title === "brief-weekly-backup";
    requireProof(["schedule", "workflow_dispatch"].includes(run.event) &&
      (backup || run.display_title === "brief-weekly-live"), "unrecognized weekly run");
    const edition = run.event === "schedule" || backup ? scheduledDay("weekly", run.created_at)
      : manualDay("weekly", run.created_at);
    if (edition !== day) continue;
    requireProof(fromMain(run, current), "invalid workflow origin");
    if (run.status !== "completed") {
      // Live senders are serialized. Never exercise the manual override while another job waits.
      requireProof(!recovery && ["queued", "pending", "waiting"].includes(run.status), "another active run");
      continue;
    }
    const target = run.id === recovery;
    if (target) {
      requireProof(run.conclusion === "failure" && run.run_attempt === 1 &&
        run.head_sha === attempts[0].workflow_run.head_sha, "wrong failed run");
    }
    if (!(await stoppedBeforeMail(api, run, target ? attempts[0] : null)))
      return { state: "uncertain", run: run.id };
    if (target) verified = true;
  }
  requireProof(!recovery || verified, "failed run missing from this edition");
  return { state: "missing" };
}
