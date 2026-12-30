// All native fetch calls are routed here, including attempted redirects.
const run = {
  id: 731, run_attempt: 1, event: "schedule", display_title: "brief-us-live",
  created_at: "2026-12-14T12:17:00Z", status: "completed", conclusion: "failure",
  head_branch: "main", head_repository_id: 1, repository_id: 1,
};
const steps = [
  "Set up job", "检查测试邮件参数", "Checkout source", "Set up Python", "安装依赖并验证",
  "恢复已推送链接", "核对并预留本期投递", "生成早报", "发送超时简讯", "记录已确认投递", "保存本次已推送链接",
].map((name, i) => ({
  name, number: i + 1, status: "completed",
  conclusion: i === 1 || i > 4 ? "skipped" : i === 4 ? "failure" : "success",
}));
const weeklySteps = [
  "Set up job", "Checkout source", "Set up Python", "安装依赖并验证",
  "恢复已推送链接", "核对周报期次", "生成周报并编译 PDF", "复核周报投递", "上传周报投递预留",
  "发送周报邮件", "发送超时简讯", "记录已确认投递", "保存本次已推送链接", "归档周报 PDF 和 JSON",
].map((name, i) => ({
  name, number: i + 1, status: "completed", conclusion: i < 6 ? "success" : i === 6 ? "failure" : "skipped",
}));
const page = (field, rows) => Response.json({ total_count: rows.length, [field]: rows });
let scenario, calls, receipt, polls;
let redirects = 0, followed = 0;

export default {
  async fetch(request) {
    const url = new URL(request.url);
    if (url.hostname === "capture.invalid") {
      if (request.method === "POST") {
        scenario = url.pathname.slice(1);
        calls = { gets: [], posts: [], alerts: [] };
        receipt = null;
        polls = 0;
        return new Response(null, { status: 204 });
      }
      return Response.json({ ...calls, redirects, followed });
    }
    if (url.hostname === "blocked.invalid") {
      followed++;
      return new Response("unexpected redirect");
    }
    if (url.pathname.endsWith("/redirect") ||
        (scenario === "redirect-mail" && url.href === "https://api.resend.com/emails")) {
      redirects++;
      return Response.redirect("https://blocked.invalid/", 302);
    }
    if (url.href === "https://discord.com/api/webhooks/123/mock-secret" && request.method === "POST") {
      calls.alerts.push({ body: await request.json(), authorized: request.headers.has("Authorization") });
      return new Response(null, { status: 204 });
    }
    if (url.href === "https://api.resend.com/emails" && request.method === "POST") {
      calls.alerts.push({ body: await request.json(), key: request.headers.get("Idempotency-Key"),
        authorized: request.headers.get("Authorization") === "Bearer test-mail" });
      return Response.json({ id: "fake-mail-id" });
    }
    if (url.hostname !== "api.github.com" || request.headers.get("Authorization") !== "Bearer test-only")
      return new Response(null, { status: 403 });
    if (request.method === "POST") {
      const body = await request.json();
      calls.posts.push({ path: url.pathname, ...body });
      if (scenario === "rejected") return new Response(null, { status: 503 });
      const market = url.pathname.includes("weekly_digest.yml") ? "weekly" :
        url.pathname.includes("_cn.yml") ? "cn" : "us";
      receipt = "delivery-" + market + "-" + body.inputs.edition_date + "-sent";
      return new Response(null, { status: 204 });
    }
    calls.gets.push(url.pathname + url.search);
    if (scenario === "persistent" || (scenario === "transient" && calls.gets.length === 1))
      return new Response(null, { status: 502 });
    if (scenario === "transient") receipt = "delivery-us-2026-12-14-sent";
    if (url.pathname.endsWith("/runs")) {
      polls++;
      if (scenario === "active" || (scenario === "last-poll" && polls <= 5)) {
        if (scenario === "active") receipt = "delivery-us-2026-12-14-sent";
        const status = scenario === "active" ? "in_progress" : "queued";
        return page("workflow_runs", [{ ...run, status, conclusion: null }]);
      }
      if (scenario === "pre-pdf") return page("workflow_runs", [{ ...run, display_title: "brief-weekly-live",
        created_at: "2026-12-13T21:17:12Z", head_sha: "abc" }]);
      return page("workflow_runs", scenario === "pre-reservation" ? [run] : []);
    }
    if (url.pathname.endsWith("/runs/731")) return Response.json(run);
    if (url.pathname.endsWith("/runs/731/jobs")) return page("jobs", [{
      id: 99, run_id: run.id, run_attempt: 1, name: "brief", status: "completed", conclusion: "failure",
      head_sha: "abc", steps: scenario === "pre-pdf" ? weeklySteps : steps,
    }]);
    if (!url.pathname.endsWith("/artifacts")) return new Response(null, { status: 404 });
    const name = url.searchParams.get("name");
    const expired = scenario === "expired" && name === "delivery-us-2026-12-14-sent";
    const orphan = scenario === "orphan" && name === "delivery-us-2026-12-14-attempt";
    const found = expired || orphan || (receipt && name === receipt);
    return page("artifacts", found ? [{ name, expired, workflow_run: {
      id: orphan || scenario === "active" ? run.id : 42, head_branch: "main", head_repository_id: 1, repository_id: 1,
    } }] : []);
  },
};
