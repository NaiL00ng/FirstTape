import assert from "node:assert/strict";
import test from "node:test";
import { guard } from "./guard.mjs";

const day = "2026-12-20";
const now = Date.parse("2026-12-21T00:17:00Z"); // Sunday 19:17 in New York
const failed = 201, delayed = 202, own = 203;
const sha = "b".repeat(40);
const repo = 251;
const base = {
  path: ".github/workflows/weekly_digest.yml", workflow_id: 252, head_branch: "main",
  repository: { id: repo }, head_repository: { id: repo }, head_sha: sha, run_attempt: 1,
  event: "workflow_dispatch", created_at: day + "T21:30:13Z", display_title: "brief-weekly-backup",
  status: "completed", conclusion: "failure",
};
const old = ["核对并预留本期投递", "生成早报", "发送超时简讯", "记录已确认投递", "保存本次已推送链接"];
const split = ["核对周报期次", "生成周报并编译 PDF", "复核周报投递", "上传周报投递预留",
               "发送周报邮件", "发送超时简讯", "记录已确认投递", "保存本次已推送链接"];
function job(run_id, id, sequence, stop) {
  return { run_id, id, run_attempt: 1, name: "brief", status: "completed", conclusion: "failure",
    head_sha: sha, steps: sequence.map((name, i) => ({
      name, status: "completed", conclusion: i < stop ? "success" : i === stop ? "failure" : "skipped",
    })) };
}

function fixture() {
  const f = {
    args: { market: "weekly", id: own, ref: "refs/heads/main", requested: "", dryRun: false,
            recoverRunId: String(failed) },
    current: { ...base, id: own, status: "in_progress", conclusion: null, created_at: new Date(now).toISOString(),
               display_title: "brief-weekly-live", head_sha: "a".repeat(40) },
    history: [{ ...base, id: failed }, { ...base, id: delayed, event: "schedule",
                display_title: "brief-weekly-live", created_at: "2026-12-21T00:01:32Z" }],
    marks: [{ id: 301, name: "delivery-weekly-" + day + "-attempt", expired: false,
              expires_at: "2027-01-03T21:31:10Z", workflow_run: { id: failed, head_branch: "main",
                repository_id: repo, head_repository_id: repo, head_sha: sha } }],
    jobs: { [failed]: [job(failed, 310, split, 3)], [delayed]: [job(delayed, 311, split, 0)] },
  };
  f.api = async (path, data) => {
    assert.equal(data, undefined, "inspection is read-only");
    const u = new URL(path, "https://example.org");
    function page(field, rows) {
      const start = (Number(u.searchParams.get("page") || 1) - 1) * 100;
      return { total_count: rows.length + (f.broken === field ? 1 : 0), [field]: rows.slice(start, start + 100) };
    }
    if (u.pathname.endsWith("/artifacts"))
      return page("artifacts", f.marks.filter(a => a.name === u.searchParams.get("name")));
    if (u.pathname.endsWith("/jobs"))
      return page("jobs", f.jobs[Number(u.pathname.split("/").at(-2))] || []);
    if (u.pathname.endsWith("/runs")) return page("workflow_runs", [f.current, ...f.history]);
    return [f.current, ...f.history].find(r => r.id === Number(u.pathname.split("/").pop()));
  };
  f.check = () => guard(f.api, f.args, now);
  return f;
}

test("manual recovery keeps the failed reservation and proves the late schedule never reached mail", async () => {
  const f = fixture();
  const saved = structuredClone(f.marks);
  assert.deepEqual(await f.check(), { day, send: true });
  assert.deepEqual(f.marks, saved);
  f.args.recoverRunId = "";
  await assert.rejects(f.check());
});

for (const [label, corrupt] of Object.entries({
  "no original reservation": f => f.marks.pop(),
  "missing target run": f => f.history.shift(),
  "invalid artifact": f => f.marks[0].id = 0,
  "expired": f => f.marks[0].expired = true,
  "expiry reached": f => f.marks[0].expires_at = new Date(now).toISOString(),
  "another origin": f => f.marks[0].workflow_run.head_repository_id++,
  "duplicate reservation": f => f.marks.push({ ...f.marks[0], id: 123 }),
  "other workflow": f => f.history[0].workflow_id++,
  "daily job": f => f.history[0].path = ".github/workflows/daily_brief.yml",
  "wrong edition": f => f.history[0].created_at = "2026-12-13T21:30:00Z",
  "old preview": f => f.history[0].display_title = "brief-weekly-preview",
  "wrong main branch": f => f.history[0].head_branch = "other",
  "wrong commit": f => f.history[0].head_sha = "a".repeat(40),
  "prior success": f => f.history[0].conclusion = "success",
  "cancelled": f => f.history[0].conclusion = "cancelled",
  "not finished": f => f.history[0].status = "queued",
  "rerun": f => f.history[0].run_attempt = 2,
  "unverified job identity": f => f.jobs[failed][0].id = 0,
  "attempt out of range": f => f.jobs[failed][0].run_attempt = 2,
  "combined generation and delivery cannot be overridden": f => f.jobs[failed] = [job(failed, 310, old, 1)],
  "missing job": f => f.jobs[failed] = [],
  "missing metadata": f => delete f.jobs[delayed][0].steps,
  "uncertain earlier run": f => f.jobs[delayed][0] = job(delayed, 42, old, 1),
  "other queued job": f => f.history[1].status = "queued",
  "other live job": f => f.history[1].status = "in_progress",
  "incomplete page": f => f.broken = "workflow_runs",
  "incomplete markers": f => f.broken = "artifacts",
  "incomplete jobs": f => f.broken = "jobs",
  "wrong recover id": f => f.args.recoverRunId = String(delayed),
  "self recovery": f => f.args.recoverRunId = String(own),
  "malformed input": f => f.args.recoverRunId += ".0",
  "cannot recover a schedule": f => f.current.event = "schedule",
  "preview": f => f.args.dryRun = true,
  "missing live flag": f => delete f.args.dryRun,
  "dated dispatch": f => f.args.requested = day,
  "manual rerun": f => f.current.run_attempt = 2,
  "wrong market": f => f.args.market = "us",
})) {
  test("weekly recovery blocks " + label, async () => {
    const f = fixture();
    corrupt(f);
    await assert.rejects(f.check());
  });
}

for (const stage of ["sent", "late-attempt", "late-sent"]) {
  test("weekly recovery cannot bypass " + stage, async () => {
    const f = fixture();
    f.marks.push({ ...f.marks[0], id: 123, name: "delivery-weekly-" + day + "-" + stage });
    if (stage === "sent") assert.equal((await f.check()).send, false);
    else await assert.rejects(f.check());
  });
}

test("all pages are checked even when the approved run is first", async () => {
  const f = fixture();
  const previews = Array.from({length: 101}, (_, i) => ({ ...base, id: i+1, display_title: "brief-weekly-preview" }));
  f.history.splice(1,0,...previews);
  assert.deepEqual(await f.check(), {day, send:true});
  f.history.at(-1).status = "queued";
  await assert.rejects(f.check());
});

test("a failed split build needs no override; missing mail metadata cannot authorize another run", async () => {
  const f = fixture();
  f.marks = [];
  f.args.recoverRunId = "";
  f.jobs[failed] = [job(failed, 211, split, 1)];
  assert.deepEqual(await f.check(), {day, send:true});
  f.jobs[failed][0].steps.splice(4, 1);
  await assert.rejects(f.check());
});

test("split recovery requires failure before SMTP and a unique matching upload", async () => {
  const f = fixture();
  f.history[0].id = 87;
  f.jobs[87] = [job(87, 224, split, 3)];
  f.marks[0].workflow_run.id = 87;
  f.marks[0].id = 899;
  f.args.recoverRunId = "87";
  assert.deepEqual(await f.check(), {day, send:true});
  f.jobs[87] = [job(87, 224, split, 4)];
  await assert.rejects(f.check());
  f.marks = [];
  f.args.recoverRunId = "";
  await assert.rejects(f.check());
});
