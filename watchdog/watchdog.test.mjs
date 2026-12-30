import test from "node:test";
import assert from "node:assert/strict";
import { editionDate, github, inspectEdition, markets, marker, scheduledDay } from "./github.mjs";
import { guard } from "./guard.mjs";
import worker, { alertFailure, check } from "./worker.mjs";

const day = "2026-12-09", instant = Date.parse(day + "T12:47:00Z");
const sunday = "2026-12-13";
const live = { id: 10, created_at: day + "T12:17:00Z", event: "schedule", display_title: "brief-us-live", status: "in_progress" };
const env = { ENABLE_SCHEDULED_DELIVERY: "true", GH_TOKEN: "test-only", GITHUB_REPOSITORY: "example/brief" };
const current = { market: "us", id: 42, ref: "refs/heads/main", requested: day };

function fixture() {
  const f = { runs: [], artifacts: [], jobs: [], posts: [], polls: 0, jobReads: 0, onPause: () => {} };
  const payload = (key, rows) => ({ total_count: rows.length, [key]: rows });
  f.api = async (path, data) => {
    const u = new URL(path, "https://example.org");
    if (data) { f.posts.push({ path, data }); return null; }
    if (u.pathname === "/actions/artifacts")
      return payload("artifacts", f.artifacts.filter(a => a.name === u.searchParams.get("name")));
    if (u.pathname.endsWith("/jobs")) {
      assert.equal(u.searchParams.get("filter"), "all");
      f.jobReads++;
      return payload("jobs", f.jobs);
    }
    if (u.pathname.startsWith("/actions/workflows/")) {
      assert.equal(u.searchParams.get("branch"), "main");
      return payload("workflow_runs", f.runs);
    }
    const id = Number(u.pathname.split("/").pop());
    if (id === current.id) return { ...live, id, ...f.currentRun };
    return f.runs.find(r => r.id === id) ?? assert.fail("unknown run " + path);
  };
  f.add = (stage, market = "us", date = day, owner = live.id) =>
    f.artifacts.push({ name: marker(market, date, stage), workflow_run: {
      id: owner, head_branch: "main", head_repository_id: 1, repository_id: 1,
    } });
  f.run = async (market = "us", request) => {
    const [stamp, cron] = {
      us: [day + "T12:47:00Z", "47 12 * * MON-FRI"],
      cn: [day + "T01:53:00Z", "53 1 * * MON-FRI"],
      weekly: [sunday + "T21:47:00Z", "47 21 * * SUN"],
    }[market];
    const tick = Date.parse(stamp);
    return check({ scheduledTime: tick, cron }, env, {
      now: () => f.now ?? tick, pause: async () => f.onPause(++f.polls),
      request: request || (async (url, init) => {
        assert.equal(init.headers.Authorization, "Bearer test-only");
        const path = url.split("/repos/example/brief")[1];
        const data = await f.api(path, init.body && JSON.parse(init.body));
        return data === null ? new Response(null, { status: 204 }) : Response.json(data);
      }),
    });
  };
  return f;
}

for (const market of ["us", "cn"]) {
  test(market + " missing run dispatches the matching edition once, even with delayed visibility", async () => {
    const f = fixture();
    f.add("sent", market === "cn" ? "us" : "cn");
    f.add("sent", market, "2026-12-08");
    f.onPause = n => { if (n === 2) f.add("sent", market); };
    await f.run(market);
    assert.deepEqual(f.posts, [{ path: "/actions/workflows/" + markets[market].workflow + "/dispatches",
      data: { ref: "main", inputs: { dry_run: false, edition_date: day } } }]);
  });
}

test("a confirmed edition is never dispatched", async () => {
  const f = fixture(); f.add("sent"); await f.run(); assert.equal(f.posts.length, 0);
});

test("weekly backup uses Sunday's own markers, workflow and preview filter", async () => {
  const f = fixture();
  f.add("sent", "us", sunday);
  f.add("sent", "weekly", "2026-12-06");
  f.runs.push({...live, event:"workflow_dispatch", display_title:"brief-weekly-preview",
    created_at:sunday + "T21:01:00Z"});
  f.onPause = () => f.add("sent", "weekly", sunday);
  await f.run("weekly");
  await f.run("weekly");
  assert.deepEqual(f.posts, [{path:"/actions/workflows/weekly_digest.yml/dispatches",
    data:{ref:"main", inputs:{dry_run:false, edition_date:sunday}}}]);
  assert.equal(f.polls, 1);
});

test("weekly automation uses Sunday's UTC slot, including on New York DST changes", async () => {
  for (const date of [sunday, "2027-03-14", "2027-11-07"]) {
    const start = Date.parse(date + "T21:17:00Z");
    for (const event of ["schedule", "workflow_dispatch"]) {
      const f = fixture();
      f.currentRun = {event, created_at:new Date(start).toISOString()};
      const args = {...current, market:"weekly", requested:event === "schedule" ? "" : date};
      for (const elapsed of [0, 7199999])
        assert.deepEqual(await guard(f.api, args, start + elapsed), {day:date, send:true});
      assert.deepEqual(await guard(f.api, args, start + 7200000), {day:date, send:false, late:true});
      f.add("sent", "weekly", date);
      assert.deepEqual(await guard(f.api, args, start + 7200000), {day:date, send:false});
    }
  }
  assert.equal(scheduledDay("weekly", "2026-12-20T21:16:59Z"), sunday);
  assert.equal(scheduledDay("weekly", "2026-12-20T21:17:00Z"), "2026-12-20");
  await assert.rejects(check({cron:"47 21 * * SUN", scheduledTime:Date.parse(day + "T21:47:00Z")},
    env, {request:async () => assert.fail("No weekday dispatch")}), /Expired/);
});

test("weekly manual delivery anchors the local calendar Sunday and rejects stale runs", async () => {
  const f = fixture();
  const args = {...current, market:"weekly", requested:""};
  for (const stamp of ["2026-12-13T05:00:00Z", "2026-12-20T04:59:59Z"]) {
    f.currentRun = {created_at:stamp, event:"workflow_dispatch"};
    assert.deepEqual(await guard(f.api, args, Date.parse(stamp)), {day:sunday, send:true});
    await assert.rejects(guard(f.api, args, Date.parse(stamp) + 86400000), /date mismatch/);
  }
  f.add("sent", "weekly", sunday);
  assert.deepEqual(await guard(f.api, args, Date.parse(f.currentRun.created_at)), {day:sunday, send:false});
  f.currentRun = {event:"schedule", created_at:sunday + "T21:17:00Z", run_attempt:2};
  await assert.rejects(guard(f.api, args, Date.parse("2026-12-14T21:17:00Z")), /date mismatch/);
  await assert.rejects(guard(f.api, {...args, requested:"2026-12-06"}, Date.parse(f.currentRun.created_at)),
    /date mismatch/);
});

test("weekly lookup includes late and manual jobs through the following weekend", async () => {
  const f = fixture();
  f.runs.push({...live, display_title:"brief-weekly-live", created_at:"2026-12-20T04:59:59Z"});
  const api = path => {
    if (path.includes("/runs?")) {
      const u = new URL(path, "https://example.org");
      assert.equal(u.pathname, "/actions/workflows/weekly_digest.yml/runs");
      assert.match(u.searchParams.get("created"), /\.\.2026-12-21T/);
    }
    return f.api(path);
  };
  for (const event of ["workflow_dispatch", "schedule"]) {
    f.runs[0].event = event;
    assert.equal((await inspectEdition(api, "weekly", sunday)).state, "running");
  }
  f.runs[0].status = "completed";
  f.add("attempt", "weekly", sunday);
  await assert.rejects(f.run("weekly"), /inspect delivery receipt/);
  assert.equal(f.posts.length, 0);
});

test("a delayed weekly check can request one late notice and no second send", async () => {
  const f = fixture();
  f.now = Date.parse("2026-12-14T12:00:00Z");
  f.onPause = () => {
    f.add("late-attempt", "weekly", sunday);
    f.add("late-sent", "weekly", sunday);
  };
  await f.run("weekly");
  await f.run("weekly");
  assert.equal(f.posts.length, 1);
  const requested = f.posts[0].data.inputs.edition_date;
  assert.equal(requested, sunday);
  const backup = fixture();
  backup.currentRun = {event:"workflow_dispatch", created_at:new Date(f.now).toISOString()};
  const args = {...current, market:"weekly", requested};
  assert.deepEqual(await guard(backup.api, args, f.now), {day:sunday, send:false, late:true});
  backup.add("late-attempt", "weekly", sunday);
  assert.deepEqual(await guard(backup.api, args, f.now), {day:sunday, send:false});
  f.now = Date.parse("2026-12-20T21:17:00Z");
  await assert.rejects(f.run("weekly"), /Expired/);
  assert.equal(f.posts.length, 1);
});
test("an active original is rechecked until receipt, without dispatch", async () => {
  const f = fixture(); f.runs.push(live); f.onPause = () => f.add("sent");
  await f.run(); assert.equal(f.posts.length, 0); assert.equal(f.polls, 1);
});
test("queued run past observation limit becomes an alert", async () => {
  const f = fixture(); f.runs.push({ ...live, status: "queued" });
  await assert.rejects(f.run(), /unconfirmed/); assert.equal(f.posts.length, 0);
});
for (const conclusion of ["failure", "cancelled", "success"]) {
  test("completed live run with missing receipt is uncertain: " + conclusion, async () => {
    const f = fixture(); f.runs.push({ ...live, status: "completed", conclusion });
    await assert.rejects(f.run(), /inspect delivery/); assert.equal(f.posts.length, 0);
  });
}
test("a preview and yesterday's production run do not satisfy today's check", async () => {
  const f = fixture();
  f.runs.push({ ...live, event: "workflow_dispatch", display_title: "brief-us-preview" },
              { ...live, created_at: "2026-12-09T02:28:40Z" }); // December 8 in New York
  f.onPause = () => f.add("sent");
  await f.run(); assert.equal(f.posts.length, 1);
});
test("legacy confirmed manual delivery suppresses the backup on rollout day", async () => {
  const f = fixture();
  f.runs.push({ ...live, display_title: "每日一手投研早报", event: "workflow_dispatch", status: "completed", conclusion: "success" });
  f.jobs.push({ steps: [{ name: "保存本次已推送链接", conclusion: "success" }] });
  await f.run(); assert.equal(f.posts.length, 0);
});
test("legacy preview is ignored only with identifiable steps", async () => {
  const f = fixture();
  f.runs.push({ ...live, display_title: "old", event: "workflow_dispatch", status: "completed", conclusion: "success" });
  assert.equal((await inspectEdition(f.api, "us", day)).state, "uncertain");
  f.jobs.push({ steps: [{ name: "生成早报", conclusion: "success" }, { name: "保存本次已推送链接", conclusion: "skipped" }] });
  assert.equal((await inspectEdition(f.api, "us", day)).state, "missing");
});
test("failed or incomplete listing cannot authorize a dispatch", async () => {
  const f = fixture();
  for (const response of [new Response(null, { status: 403 }), Response.json({total_count: 1, artifacts: []})]) {
    await assert.rejects(f.run("us", async (u, init) => { assert.equal(init.method, "GET"); return response; }));
  }
});
test("an ambiguous dispatch response never causes a second POST", async () => {
  const f = fixture(); let posts = 0;
  await assert.rejects(f.run("us", async (url, init) => {
    if (init.method === "POST") { posts++; throw Error("connection lost after POST"); }
    return Response.json(await f.api(url.split("/repos/example/brief")[1]));
  }), /connection lost/);
  assert.equal(posts, 1);
});
test("lookup follows pagination", async () => {
  const f = fixture();
  const preview = { ...live, event: "workflow_dispatch", display_title: "brief-us-preview" };
  const api = (path) => !path.includes("/workflows/") ? f.api(path) : {
    total_count: 101, workflow_runs: path.endsWith("page=1") ? Array.from({length:100}, (_, i) => ({...preview, id:100 + i})) : [live],
  };
  assert.equal((await inspectEdition(api, "us", day)).state, "running");
});
test("a late cron callback or invalid event cannot send another day's report", async () => {
  const noCall = async () => assert.fail("no GitHub call expected");
  await assert.rejects(check({cron: markets.cn.cron, scheduledTime: instant}, env,
    {now: () => instant + 86400000, request: noCall}), /Expired/);
  await assert.rejects(check({cron: "unknown"}, env, {request: noCall}), /Unknown cron/);
});
test("market-local issue keys include DST and date boundaries", () => {
  assert.equal(editionDate("us", "2026-12-09T04:59:00Z"), "2026-12-08");
  assert.equal(editionDate("us", "2026-07-06T04:01:00Z"), "2026-07-06");
  assert.equal(editionDate("cn", "2026-12-08T16:01:00Z"), day);
});
test("guard reserves only a missing issue; delayed primary skips after backup success", async () => {
  const f = fixture(); f.runs.push(live);
  assert.deepEqual(await guard(f.api, current, instant), {day, send: true});
  f.add("sent");
  assert.deepEqual(await guard(f.api, current, instant), {day, send: false});
});
test("guard blocks partial delivery and rerunning the same uncertain attempt", async () => {
  const f = fixture(); f.runs.push({ ...live, status: "completed" }); f.add("attempt");
  await assert.rejects(guard(f.api, current, instant), /already have started/);
  const self = fixture(); self.add("attempt", "us", day, current.id);
  await assert.rejects(guard(self.api, current, instant), /already have started/);
});
test("guard refuses stale reruns, wrong requested date, and non-main refs", async () => {
  const f = fixture();
  f.currentRun = { run_attempt: 2 };
  await assert.rejects(guard(f.api, current, instant + 86400000), /date mismatch/);
  await assert.rejects(guard(f.api, {...current, requested:"2026-12-08"}, instant), /date mismatch/);
  await assert.rejects(guard(f.api, {...current, ref:"refs/heads/topic"}, instant), /main/);
});

for (const [market, created_at] of [
  ["us", "2026-12-12T05:53:25Z"], ["cn", "2026-12-11T16:30:00Z"],
  ["us", "2026-12-14T11:59:00Z"], ["cn", "2026-12-13T01:53:00Z"],
]) {
  test(market + " delayed primary belongs to Friday at " + created_at, async () => {
    const f = fixture(), friday = "2026-12-11";
    f.currentRun = { created_at };
    const run = () => guard(f.api, {...current, market, requested:""}, Date.parse(created_at));
    assert.deepEqual(await run(), {day:friday, send:false, late:true});
    f.add("late-attempt", market, friday);
    assert.deepEqual(await run(), {day:friday, send:false});
    f.artifacts.length = 0;
    f.add("late-sent", market, friday);
    assert.deepEqual(await run(), {day:friday, send:false});
    f.artifacts.length = 0;
    f.add("sent", market, friday);
    assert.deepEqual(await run(), {day:friday, send:false});
  });
}

for (const [market, open] of [["us","12:17"], ["cn","01:23"]]) {
  test(market + " primary and dated backup have the same half-open two-hour window", async () => {
    for (const event of ["schedule", "workflow_dispatch"]) {
      const f = fixture(), created_at = "2026-07-06T" + open + ":00Z";
      const start = Date.parse(created_at), target = "2026-07-06";
      f.currentRun = {event, created_at};
      const args = {...current, market, requested:event === "schedule" ? "" : target};
      for (const elapsed of [0, 7199999])
        assert.deepEqual(await guard(f.api, args, start + elapsed), {day:target,send:true});
      assert.deepEqual(await guard(f.api, args, start + 7200000), {day:target,send:false,late:true});
      f.add("attempt", market, target, current.id);
      await assert.rejects(guard(f.api, args, start + 7200000), /already have started/);
    }
  });
}

test("a previous day's late primary cannot suppress today's backup", async () => {
  const f = fixture();
  f.runs.push({...live, created_at:day + "T05:53:25Z", status:"completed", conclusion:"success"});
  f.runs.push({...live, event:"workflow_dispatch", display_title:"brief-us-backup",
    created_at:day + "T05:50:25Z", status:"completed", conclusion:"success"});
  f.onPause = () => f.add("sent");
  await f.run();
  assert.equal(f.posts.length, 1);
});
test("a delayed Worker checks a notice receipt and never requests a second one", async () => {
  const f = fixture();
  f.now = Date.parse(day + "T15:01:00Z");
  f.onPause = () => { f.add("late-attempt"); f.add("late-sent"); };
  await f.run();
  const { inputs } = f.posts[0].data;
  f.currentRun = {event:"workflow_dispatch",created_at:new Date(f.now).toISOString()};
  const before = fixture();
  before.currentRun = f.currentRun;
  assert.deepEqual(await guard(before.api, {...current,requested:inputs.edition_date}, f.now),
    {day,send:false,late:true});
  await f.run();
  assert.equal(f.posts.length, 1);
});
test("manual live delivery stays available on weekends and after a deadline notice", async () => {
  const f = fixture(), stamp = "2026-12-12T16:00:00Z";
  f.currentRun = {created_at:stamp, event:"workflow_dispatch"};
  const args = {...current, requested:""};
  assert.deepEqual(await guard(f.api, args, Date.parse(stamp)), {day:"2026-12-12",send:true});
  f.currentRun.created_at = day + "T18:00:00Z";
  f.add("attempt"); f.add("late-attempt"); f.add("late-sent");
  f.runs.push({...live, status:"completed"});
  f.jobs.push({steps:[{name:"生成早报",conclusion:"success"}]});
  assert.deepEqual(await guard(f.api, args, Date.parse(f.currentRun.created_at)), {day,send:true});
  f.add("attempt", "us", day, current.id);
  await assert.rejects(guard(f.api, args, Date.parse(f.currentRun.created_at)), /already have started/);
});
test("the Worker ignores a weekend callback and never dispatches an expired edition", async () => {
  for (const stamp of ["2026-12-12T12:47:00Z",day+"T14:17:00Z"]) {
    const time = Date.parse(stamp);
    await assert.rejects(check({cron:markets.us.cron,scheduledTime:time}, env, {
      now:()=>time, request:async () => assert.fail("unexpected request"),
    }), /Expired/);
  }
});
test("guard blocks a cancelled run with missing or incomplete evidence", async () => {
  const f = fixture(); f.runs.push({ ...live, status:"completed", conclusion:"cancelled" });
  await assert.rejects(guard(f.api, current, instant), /already have started/);
  f.jobs.push({ steps:[{name:"生成早报",conclusion:"cancelled"}] });
  await assert.rejects(guard(f.api, current, instant), /already have started/);
});

function beforeReservation(conclusion = "failure") {
  const f = fixture();
  f.runs.push({...live, status:"completed", conclusion, run_attempt:1});
  const names = ["Set up job", "Checkout source", "Set up Python",
    "安装依赖并验证", "恢复已推送链接", "核对并预留本期投递", "生成早报",
    "发送超时简讯", "记录已确认投递", "保存本次已推送链接"];
  f.jobs.push({name:"brief", run_id:live.id, run_attempt:1, status:"completed", conclusion,
    steps:names.map((name, i) => ({name, number:i+1, status:"completed",
      conclusion:i < 3 ? "success" : i === 3 ? conclusion : "skipped"}))});
  return f;
}

for (const reason of ["failure", "cancelled"]) {
  test("worker and guard accept proven pre-reservation " + reason, async () => {
    const f = beforeReservation(reason);
    f.onPause = () => f.add("sent");
    await f.run();
    assert.equal(f.posts.length, 1);
    assert.equal(f.jobReads, 1);
    f.artifacts.length = 0;
    assert.equal((await guard(f.api, current, instant)).send, true);
  });
}

test("ambiguous steps, attempts or job ownership never grant a retry", async () => {
  for (const change of [
    (job, f) => f.jobs.pop(),
    job => delete job.steps,
    job => job.steps.splice(5, 1),
    job => job.steps.pop(),
    job => job.steps[5].conclusion = "failure",
    job => job.steps[6].conclusion = "success",
    job => job.steps[7].conclusion = "cancelled",
    job => job.steps[3].conclusion = "success",
    job => job.steps[5].status = "in_progress",
    job => job.run_id++,
    job => job.steps[6].number++,
    job => job.steps[0].number = 0,
    job => job.steps.push({...job.steps[6], number:11, conclusion:"success"}),
    (job, f) => { job.run_id = null; f.runs[0].id = null; },
    (job, f) => f.runs[0].run_attempt++,
    (job, f) => f.jobs.push({...job, steps:[]}),
  ]) {
    const f = beforeReservation();
    change(f.jobs[0], f);
    assert.equal((await inspectEdition(f.api, "us", day)).state, "uncertain", change.toString());
    await assert.rejects(guard(f.api, current, instant), /already have started/);
    assert.equal(f.posts.length, 0);
  }
});

test("a late notice prevents a different failed run from being exempted by the guard", async () => {
  const f = beforeReservation();
  f.add("late-attempt", "us", day, 78);
  f.add("late-sent", "us", day, 78);
  await assert.rejects(guard(f.api, {...current, requested:""}, instant), /already have started/);
  assert.equal(f.jobReads, 0);
});

test("receipt, reservations and active runs take precedence over job lookups", async () => {
  for (const [stage, state] of [["sent","sent"], ["attempt","uncertain"],
    ["late-attempt","uncertain"], ["late-sent","notified"], [null,"running"]]) {
    const f = beforeReservation();
    if (stage) f.add(stage);
    else f.runs.push({...live,id:11});
    assert.equal((await inspectEdition(f.api, "us", day)).state, state);
    assert.equal(f.jobReads, 0);
  }
});

test("all attempts of a rerun must have stopped before reservation", async () => {
  const f = beforeReservation();
  f.runs[0].run_attempt = 2;
  f.jobs.push({...structuredClone(f.jobs[0]), run_attempt:2});
  assert.equal((await inspectEdition(f.api, "us", day)).state, "missing");
  f.jobs[0].steps[5].conclusion = "success";
  assert.equal((await inspectEdition(f.api, "us", day)).state, "uncertain");
});

test("confirmation polls reuse only the same completed attempt's proof", async () => {
  const f = beforeReservation();
  f.onPause = n => {
    if (n === 3) f.runs[0].run_attempt++;
  };
  await assert.rejects(f.run(), /inspect delivery receipt/);
  assert.equal(f.posts.length, 1);
  assert.equal(f.jobReads, 2);
});

test("an unchanged completed run is checked afresh by the next invocation", async () => {
  const f = beforeReservation();
  f.onPause = n => { if (n === 2) f.add("sent"); };
  await f.run();
  assert.equal(f.jobReads, 1);
  f.artifacts.length = 0;
  f.jobs[0].steps[5].conclusion = "success";
  await assert.rejects(f.run(), /inspect delivery receipt/);
  assert.equal(f.posts.length, 1);
  assert.equal(f.jobReads, 2);
});

for (const stage of ["sent", "attempt", "late-attempt", "late-sent"]) {
  test("expired " + stage + " blocks worker and guard even without any other marker", async () => {
    const f = beforeReservation();
    f.add(stage);
    f.artifacts[0].expired = true;
    await assert.rejects(f.run(), /expired.*delivery-us/i);
    await assert.rejects(guard(f.api, current, instant), /expired.*delivery-us/i);
    assert.equal(f.posts.length, 0);
    assert.equal(f.jobReads, 0);
  });
}

test("stale expires_at overrides expired=false on a historical receipt", async () => {
  const f = fixture(); f.add("sent");
  Object.assign(f.artifacts[0], {expired:false, expires_at:"2000-01-01T00:00:00Z"});
  await assert.rejects(f.run(), /expired/i);
  assert.equal(f.posts.length, 0);
});

test("a stale duplicate or unreadable expiration cannot authorize delivery", async () => {
  for (const expires_at of ["invalid", "2000-01-01T00:00:00Z"]) {
    const f = fixture();
    f.add("sent");
    f.add("sent");
    f.artifacts[1].expires_at = expires_at;
    await assert.rejects(f.run(), /expir/i);
    assert.equal(f.posts.length, 0);
  }
});

test("an expired reservation cannot be hidden by a late notice from the same run", async () => {
  const f = fixture();
  f.add("attempt");
  f.artifacts[0].expired = true;
  f.add("late-attempt");
  f.add("late-sent");
  await assert.rejects(f.run(), /expired/i);
  assert.equal(f.posts.length, 0);
});

test("last-poll dispatch still waits for its receipt, without a second POST", async () => {
  const f = fixture(); f.runs.push(live);
  f.onPause = n => {
    if (n === 5) f.runs.length = 0;
    if (n === 7) f.add("sent");
  };
  await f.run();
  assert.equal(f.posts.length, 1);
  assert.equal(f.polls, 7);
});

test("an accepted last-poll backup has a bounded, distinct confirmation timeout", async () => {
  const f = fixture(); f.runs.push(live);
  f.onPause = n => { if (n === 5) f.runs.length = 0; };
  await assert.rejects(f.run(), /backup.*accepted.*unconfirmed/i);
  assert.equal(f.polls, 7);
  assert.equal(f.posts.length, 1);
});

test("scheduled handler alerts once on an orphan with no credentials in the alert", async t => {
  const f = beforeReservation();
  f.add("attempt");
  const webhook = "https://discord.com/api/webhooks/123/private-value";
  const alerts = [];
  t.mock.method(globalThis, "fetch", async (url, init) => {
    if (String(url) === webhook) {
      alerts.push(init);
      return new Response(null, {status:204});
    }
    assert.equal(init.method, "GET");
    return Response.json(await f.api(String(url).split("/repos/example/brief")[1]));
  });
  await assert.rejects(worker.scheduled({cron:markets.us.cron, scheduledTime:instant},
    {...env, ALERT_WEBHOOK_URL:webhook}, {now:()=>instant}), /inspect delivery receipt.*10/);
  assert.equal(alerts.length, 1);
  assert.equal(alerts[0].headers.Authorization, undefined);
  assert.doesNotMatch(alerts[0].body, /test-only|private-value/);
  assert.deepEqual(JSON.parse(alerts[0].body).allowed_mentions.parse, []);
  assert.equal(f.jobReads, 0);
});

test("transport errors cannot copy GitHub or Discord secrets into an alert", async t => {
  const webhook = "https://discord.com/api/webhooks/123/mock-secret";
  const alerts = [];
  t.mock.method(globalThis, "fetch", async (url, init) => {
    if (String(url) !== webhook) throw Error("transport failure " + env.GH_TOKEN + " " + webhook);
    alerts.push(init.body);
    return new Response(null, {status:204});
  });
  // Another edition is eligible for its own alert, but duplicate callbacks stay quiet.
  const next = instant + 86400000;
  for (let i = 0; i < 2; i++)
    await assert.rejects(worker.scheduled({cron:markets.us.cron, scheduledTime:next},
      {...env, ALERT_WEBHOOK_URL:webhook}, {now:()=>next, pause:async()=>{}}), /two reads/);
  assert.equal(alerts.length, 1);
  assert.doesNotMatch(alerts[0], /test-only|mock-secret/);
});

test("wall time budget stops slow polling before another external request", async () => {
  const f = fixture(); f.runs.push(live);
  f.onPause = () => { f.now = instant + 13*60000; };
  await assert.rejects(f.run(), /budget/);
  assert.equal(f.polls, 1);
  assert.equal(f.posts.length, 0);
});

function largeHistory(count) {
  const f = beforeReservation();
  f.calls = 0;
  f.runs = Array.from({length:count}, (_, i) => ({...f.runs[0], id:100+i}));
  const api = f.api;
  f.api = async (url, data) => {
    f.calls++;
    const path = new URL(url, "https://example.org").pathname;
    if (path.endsWith("/jobs")) f.jobs[0].run_id = Number(path.split("/").at(-2));
    if (data) f.add("sent");
    return api(url, data);
  };
  return f;
}

test("a large history cannot exhaust the alert budget or trigger an unverified dispatch", async () => {
  const f = largeHistory(80);
  await assert.rejects(f.run(), /budget/);
  assert.ok(f.calls < 50);
  assert.equal(f.posts.length, 0);
});

test("a dispatch at the request limit still gets a final receipt lookup", async () => {
  const f = largeHistory(42);
  await f.run();
  assert.equal(f.calls, 49);
  assert.equal(f.posts.length, 1);
  assert.equal(f.polls, 1);
});
test("markers from a different branch or fork cannot satisfy an edition", async () => {
  const f = fixture(); f.add("sent"); f.artifacts[0].workflow_run.head_branch = "feature";
  assert.equal((await inspectEdition(f.api, "us", day)).state, "missing");
  f.artifacts[0].workflow_run.head_branch = "main"; f.artifacts[0].workflow_run.head_repository_id = 2;
  assert.equal((await inspectEdition(f.api, "us", day)).state, "missing");
});
test("an unreadable reservation cannot authorize a new delivery", async () => {
  const f = fixture(); f.add("attempt"); delete f.artifacts[0].workflow_run;
  await assert.rejects(f.run(), /artifact origin/); assert.equal(f.posts.length, 0);
});
test("alert sends no mentions or GitHub credentials", async () => {
  let calls = 0;
  await alertFailure({...env, ALERT_WEBHOOK_URL:"https://discord.com/api/webhooks/test"}, "check run 123",
    async (target, init) => {
      assert.equal(target.hostname, "discord.com");
      assert.deepEqual(JSON.parse(init.body), {content:"check run 123",allowed_mentions:{parse:[]}});
      assert.equal(init.headers.Authorization, undefined); calls++; return new Response(null,{status:204});
    });
  assert.equal(calls, 1);
});
test("missing credentials fail closed", () => {
  assert.throws(() => github("example/brief", ""), /settings/);
});

test("the retired weekly cron and any check before +30m stay silent", async t => {
  const slot = Date.parse(sunday + "T21:47:00Z");
  let requests = 0;
  t.mock.method(globalThis, "fetch", async () => { requests++; throw Error("no requests allowed"); });
  for (const [cron, scheduledTime, now] of [
    ["30 21 * * SUN", slot - 17*60000, slot],
    ["47 21 * * SUN", slot - 1, slot],
    ["47 21 * * SUN", slot, slot - 1],
  ]) {
    await worker.scheduled({cron, scheduledTime}, {...env, ALERT_WEBHOOK_URL:"https://discord.com/api/webhooks/mock"},
      {now:()=>now, pause:async()=>{}});
  }
  assert.equal(requests, 0);
});

test("only the real skipped test-mail precheck is benign before a failed daily job", async () => {
  const f = beforeReservation();
  const steps = f.jobs[0].steps;
  steps.splice(1, 0, {...steps[0], name:"检查测试邮件参数", conclusion:"skipped"});
  steps.forEach((s,i) => { s.number = i+1; });
  assert.equal((await inspectEdition(f.api, "us", day)).state, "missing");
  assert.equal((await guard(f.api, current, instant)).send, true);
  steps[1].name = "unrecognized";
  assert.equal((await inspectEdition(f.api, "us", day)).state, "uncertain");
  steps[1].name = "检查测试邮件参数";
  steps[2].conclusion = "skipped";
  assert.equal((await inspectEdition(f.api, "us", day)).state, "uncertain");
});

function stoppedWeekly() {
  const f = beforeReservation();
  Object.assign(f.runs[0], {created_at:sunday + "T21:17:11Z", display_title:"brief-weekly-live", head_sha:"abc"});
  const job = f.jobs[0];
  job.head_sha = "abc";
  job.steps = ["Set up job", "Checkout source", "Set up Python",
    "安装依赖并验证", "恢复已推送链接", "核对周报期次", "生成周报并编译 PDF", "复核周报投递",
    "上传周报投递预留", "发送周报邮件", "发送超时简讯", "记录已确认投递", "保存本次已推送链接",
    "归档周报 PDF 和 JSON"].map((name, i) => ({name, number:i+1, status:"completed",
      conclusion:i < 6 ? "success" : i === 6 ? "failure" : "skipped"}));
  return f;
}

test("a failed weekly PDF build with no reservation is safe to retry once", async () => {
  const f = stoppedWeekly();
  f.onPause = () => f.add("sent", "weekly", sunday);
  await f.run("weekly");
  assert.equal(f.posts.length, 1);
  assert.equal(f.jobReads, 1);
});

test("incomplete weekly evidence, a different SHA or a started reservation block the Worker", async () => {
  for (const change of [
    job => job.steps.splice(8,1),
    job => job.head_sha = "other",
    job => job.steps[8].conclusion = "failure",
    job => job.steps[9].conclusion = "success",
    job => { job.steps[6].conclusion = job.steps[7].conclusion = "success"; job.steps[8].conclusion = "failure"; },
  ]) {
    const f = stoppedWeekly();
    change(f.jobs[0]);
    assert.equal((await inspectEdition(f.api, "weekly", sunday)).state, "uncertain");
    assert.equal(f.posts.length, 0);
  }
});

const mail = {...env, RESEND_API_KEY:"mail-secret", EMAIL_TO:"operator@example.org",
  EMAIL_FROM:"Watchdog <alerts@example.org>", ALERT_WEBHOOK_URL:"https://discord.com/api/webhooks/mock-secret"};
const tick = {cron:markets.us.cron, scheduledTime:instant};
const fast = {now:()=>instant, pause:async()=>{}};

test("temporary read errors recover silently, never retry a POST", async t => {
  const f = fixture();
  f.add("sent");
  let gets = 0, posts = 0;
  t.mock.method(globalThis, "fetch", async (url, init) => {
    if (init.method === "POST") { posts++; return Response.json({id:"not expected"}); }
    if (++gets === 1) return new Response(null, {status:503});
    return Response.json(await f.api(url.split("/repos/example/brief")[1]));
  });
  await worker.scheduled(tick, mail, fast);
  assert.equal(gets, 2);
  assert.equal(posts, 0);
});

test("a failed dispatch gets one structured Resend alert, never a second dispatch or Discord", async t => {
  const f = fixture(), sent = [];
  let dispatches = 0;
  t.mock.method(globalThis, "fetch", async (url, init) => {
    if (String(url).startsWith("https://api.github.com/")) {
      if (init.method === "GET") return Response.json(await f.api(url.split("/repos/example/brief")[1]));
      dispatches++;
      return new Response("sensitive body", {status:503});
    }
    sent.push({url:String(url), ...init});
    return Response.json({id:"mock-id"});
  });
  await assert.rejects(worker.scheduled(tick, mail, fast), /503/);
  assert.equal(dispatches, 1);
  assert.equal(sent.length, 1);
  const call = sent[0], body = JSON.parse(call.body);
  assert.equal(call.method, "POST");
  assert.equal(call.url, "https://api.resend.com/emails");
  assert.equal(call.headers.Authorization, "Bearer mail-secret");
  assert.equal(call.headers["Idempotency-Key"], "watchdog/example/brief/us/" + day);
  assert.equal(call.redirect, "error");
  assert.ok(call.signal instanceof AbortSignal);
  assert.deepEqual(body.to, [mail.EMAIL_TO]);
  assert.equal(body.from, mail.EMAIL_FROM);
  assert.match(body.subject, /Watchdog.*US.*2026-12-09/);
  assert.match(body.text, /503/);
  assert.match(body.text, /https:\/\/github.com\/example\/brief\/actions\/workflows\/daily_brief.yml/);
  assert.doesNotMatch(call.body, /sensitive body|test-only|mail-secret|mock-secret/);
});

test("two failed reads yield only one redacted alert per callback with a stable per-edition key", async t => {
  const keys = [], logs = [];
  let gets = 0;
  t.mock.method(console, "error", (...args) => logs.push(args.join(" ")));
  t.mock.method(globalThis, "fetch", async (url, init) => {
    if (init.method === "GET") {
      gets++;
      throw TypeError("network problem " + Object.values(mail).join(" ") + " private-payload");
    }
    keys.push(init.headers["Idempotency-Key"]);
    logs.push(JSON.parse(init.body).text);
    return Response.json({id:"mock-id"});
  });
  for (const event of [tick,tick,{cron:markets.cn.cron,scheduledTime:Date.parse(day+"T01:53:00Z")}]) {
    await assert.rejects(worker.scheduled(event, mail, {...fast,now:()=>event.scheduledTime}), error => {
      logs.push(error.message); return true;
    });
  }
  assert.equal(gets, 6);
  assert.deepEqual(keys, ["us","us","cn"].map(m => "watchdog/example/brief/" + m + "/" + day));
  assert.doesNotMatch(logs.join(" "), /private-payload|test-only|mail-secret|mock-secret|example.org/);
});

test("invalid recipients and rejected or ambiguous Resend responses cannot leak secrets or fall through", async t => {
  for (const [to, status] of [["",null], ["a@example.org\nBcc: b@example.org",null],
    ["x@example.org",403], ["x@example.org",200], ["x@example.org",302], ["x@example.org",-1]]) {
    let posts = 0;
    const mock = t.mock.method(globalThis, "fetch", async (url, init) => {
      if (init.method === "GET") return new Response(null, {status:403});
      posts++;
      assert.equal(url, "https://api.resend.com/emails");
      if (status === -1) throw TypeError(mail.RESEND_API_KEY);
      return Response.json({error: mail.RESEND_API_KEY}, {status});
    });
    await assert.rejects(worker.scheduled(tick, {...mail, EMAIL_TO:to}, fast), error => {
      assert.match(error.message, /Resend/);
      assert.doesNotMatch(error.message, /example.org|mail-secret|mock-secret|test-only/);
      return true;
    });
    assert.equal(posts, Number(status !== null));
    mock.mock.restore();
  }
});

test("changing totals or duplicate runs across pages never prove an edition is missing", async () => {
  const f = fixture();
  const previews = Array.from({length:100}, (_, i) =>
    ({ ...live, id:100 + i, event:"workflow_dispatch", display_title:"brief-us-preview" }));
  for (const end of [{total_count:100, workflow_runs:[]}, {total_count:101, workflow_runs:previews.slice(0,1)}]) {
    const api = path => !path.includes("/workflows/") ? f.api(path) :
      path.endsWith("page=1") ? {total_count:101, workflow_runs:previews} : end;
    await assert.rejects(inspectEdition(api, "us", day), /workflow_runs/);
  }
});

test("disabled and unconfigured watchdogs cannot contact GitHub", async t => {
  const fetch = t.mock.method(globalThis, "fetch", () => { throw Error("unexpected network"); });
  const tick = { cron: markets.us.cron, scheduledTime: instant };
  for (const settings of [
    {...env, ENABLE_SCHEDULED_DELIVERY: undefined},
    {...env, ENABLE_SCHEDULED_DELIVERY: "false"},
    {...env, GITHUB_REPOSITORY: "OWNER/REPO"},
  ]) await worker.scheduled(tick, settings);
  assert.equal(fetch.mock.callCount(), 0);
});

test("only the first unambiguous skipped schedule is ignored", async () => {
  const f = fixture();
  const run = {...live, run_attempt:1, status:"completed", conclusion:"skipped", display_title:"brief-us-disabled"};
  f.runs.push(run);
  assert.equal((await inspectEdition(f.api, "us", day)).state, "missing");
  run.run_attempt++;
  assert.notEqual((await inspectEdition(f.api, "us", day)).state, "missing");
});

test("SHA pins do not change stable labels and an unrecognized checkout step blocks retry", async () => {
  const f = beforeReservation();
  assert.equal((await inspectEdition(f.api, "us", day)).state, "missing");
  f.jobs[0].steps[1].name = "Run actions/checkout@" + "f".repeat(40);
  assert.equal((await inspectEdition(f.api, "us", day)).state, "uncertain");
});
