import worker, { alertFailure } from "./worker.mjs";
import { github } from "./github.mjs";

const env = { ENABLE_SCHEDULED_DELIVERY: "true",
  GITHUB_REPOSITORY: "example/brief", GH_TOKEN: "test-only",
  ALERT_WEBHOOK_URL: "https://discord.com/api/webhooks/123/mock-secret",
};
const emailEnv = {...env, RESEND_API_KEY:"test-mail", EMAIL_TO:"recipient@example.org"};
const capture = async () => (await fetch("https://capture.invalid/")).json();

async function scenario(name, event, file, { dispatch = false, alert, pauses, repeat = false, email = false }) {
  await fetch("https://capture.invalid/" + name, { method: "POST" });
  let now = event.scheduledTime + 58502;
  let waits = 0;
  const clock = {
    now: () => now,
    pause: async ms => { waits++; now += ms; },
  };
  let failure;
  try {
    await worker.scheduled(event, email ? emailEnv : env, clock);
    if (repeat) await worker.scheduled(event, email ? emailEnv : env, clock);
  } catch (error) {
    failure = error;
  }

  const { gets, posts, alerts } = await capture();
  if (failure && !alert?.test(failure.message)) throw failure;
  if (alert && !failure) throw Error(name + ": expected error");
  const market = { "daily_brief_cn.yml": "cn", "daily_brief.yml": "us", "weekly_digest.yml": "weekly" }[file];
  const day = new Date(event.scheduledTime).toISOString().slice(0, 10);
  const sentReads = gets.filter(path => path.includes("/artifacts?name=delivery-" + market + "-" + day + "-sent&"));
  if (waits !== pauses || sentReads.length < 1 + pauses + Number(repeat))
    throw Error(name + ": unexpected polling");
  if (posts.length !== Number(dispatch)) throw Error(name + ": wrong dispatch count");
  if (dispatch) {
    const call = posts[0];
    if (call.path !== "/repos/example/brief/actions/workflows/" + file + "/dispatches" ||
        call.ref !== "main" || call.inputs.dry_run !== false || call.inputs.edition_date !== day)
      throw Error(name + ": wrong backup dispatch for " + file);
  }
  if (alerts.length !== (alert ? 1 : 0)) throw Error(name + ": wrong alert count");
  if (alert && email) {
    const { body, authorized, key } = alerts[0];
    if (!authorized || key !== "watchdog/example/brief/" + market + "/" + day ||
        body.to?.[0] !== emailEnv.EMAIL_TO || !body.subject.includes(day) || !alert.test(body.text) ||
        !body.text.includes("/actions/workflows/" + file) || /test-only|test-mail|mock-secret/.test(JSON.stringify(body)))
      throw Error(name + ": unsafe or incomplete Resend alert");
  } else if (alert) {
    const { body, authorized } = alerts[0];
    if (!alert.test(body.content) || authorized || JSON.stringify(body.allowed_mentions?.parse) !== "[]" ||
        JSON.stringify(body).includes(env.GH_TOKEN) || JSON.stringify(body).includes("mock-secret"))
      throw Error(name + ": unsafe or incomplete Discord alert");
  }
  if (name === "orphan" && !gets.some(path => path.endsWith("/runs/731")))
    throw Error("Reservation owner status was not checked");
  if (name === "pre-reservation" && !gets.some(path => path.includes("/runs/731/jobs?")))
    throw Error("Backup did not verify job steps");
  if (name === "last-poll" && gets.filter(path => path.includes("/runs?")).length !== 6)
    throw Error("Expected five active polls then a missing run");
}

async function rejectsRedirect(call) {
  try {
    await call();
  } catch (error) {
    if (error instanceof TypeError && /redirect/i.test(error.message)) return;
    throw error;
  }
  throw Error("A redirect was accepted");
}

export default {
  async test(_, { CRONS }) {
    for (const [date, time, days, file] of [
      ["2026-12-14", "01:53", "MON-FRI", "daily_brief_cn.yml"],
      ["2026-12-13", "21:47", "SUN", "weekly_digest.yml"],
      ["2026-12-14", "12:47", "MON-FRI", "daily_brief.yml"],
    ]) {
      const scheduledTime = Date.parse(date + "T" + time + ":00Z");
      const [hour, minute] = time.split(":").map(Number);
      const cron = CRONS.find(value => value === minute + " " + hour + " * * " + days);
      if (!cron) throw Error("Missing production cron for " + file);
      const event = { cron, scheduledTime };
      await scenario("missing", event, file, { dispatch: true, pauses: 1, repeat: true });
      if (file === "weekly_digest.yml") {
        await scenario("pre-pdf", event, file, { dispatch: true, pauses: 1, email: true });
        await scenario("rejected", event, file, { dispatch: true, pauses: 0, email: true, alert: /503/ });
      }
      if (file === "daily_brief.yml") {
        await scenario("active", event, file, { pauses: 1 });
        await scenario("transient", event, file, { pauses: 1, email: true });
        await scenario("persistent", event, file, { pauses: 1, email: true, alert: /502/ });
        await scenario("orphan", event, file, { pauses: 0, alert: /inspect delivery receipt.*731/i });
        await scenario("pre-reservation", event, file, { dispatch: true, pauses: 1 });
        await scenario("expired", event, file, { pauses: 0, email: true, alert: /expired/i });
        await scenario("last-poll", event, file, { dispatch: true, pauses: 6 });
      }
    }
    const api = github(env.GITHUB_REPOSITORY, env.GH_TOKEN);
    await rejectsRedirect(() => api("/redirect"));
    await rejectsRedirect(() => alertFailure({
      ALERT_WEBHOOK_URL: "https://discord.com/api/webhooks/redirect",
    }, "test-only redirect"));
    await fetch("https://capture.invalid/redirect-mail", { method: "POST" });
    await rejectsRedirect(() => alertFailure(emailEnv, "mock alert", fetch, { market:"us", day:"2026-12-14" }));
    const { redirects, followed } = await capture();
    if (redirects !== 3 || followed !== 0) throw Error("Unexpected outbound requests");
  },
};
