import { editionDate, github, githubTimeout, inWindow, inspectEdition, markets, scheduledDay, startTime } from "./github.mjs";

const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const MINUTE = 60_000;
// Leave one request for the first receipt check after dispatch and one for the alert.
const REQUESTS_BEFORE_CONFIRMATION = 48;

class IgnoreTick extends Error {}

export async function check(event, env, { request = fetch, pause = sleep, now = Date.now } = {}) {
  const market = Object.keys(markets).find(key => markets[key].cron === event.cron);
  if (!market) throw new IgnoreTick("Unknown cron");
  const day = editionDate(market, event.scheduledTime);
  const label = market + "/" + day;
  const due = startTime(market, day) + 30 * MINUTE;
  if (!inWindow(market, day, event.scheduledTime) || event.scheduledTime < due || now() < due)
    throw new IgnoreTick("Expired or premature check: " + label);
  let submitted = false;
  const deadline = now() + 12 * MINUTE;
  const provenFailures = new Set(); // Only completed attempts in this invocation. Always refresh markers.
  let calls = 0;
  function requireBudget(duration) {
    const limit = REQUESTS_BEFORE_CONFIRMATION + (submitted ? 1 : 0);
    const until = deadline + (submitted ? MINUTE + githubTimeout : 0);
    if (calls >= limit || now() + duration > until)
      throw Error(label + (submitted ? ": backup accepted, confirmation" : ": check") + " budget exhausted");
  }
  const api = github(env.GITHUB_REPOSITORY, env.GH_TOKEN, async (url, init) => {
    // One retry for a transient read only. Every attempt consumes the same
    // request and wall-clock budgets. A timed-out POST may already have landed.
    for (let attempt = 0; ; attempt++) {
      requireBudget(githubTimeout);
      const retryable = init.method === "GET" && attempt === 0;
      calls++;
      try {
        const response = await request(url, attempt ? {...init, signal: AbortSignal.timeout(githubTimeout)} : init);
        if (!retryable || !(response.status >= 500 || [408, 429].includes(response.status))) return response;
        await response.body?.cancel();
      } catch {
        if (!retryable) throw Error("GitHub " + init.method + " connection lost or timed out");
      }
      requireBudget(1500 + githubTimeout);
      await pause(1500);
    }
  });
  let lastPoll = 5;
  for (let poll = 0; poll <= lastPoll; poll++) {
    if (scheduledDay(market, now()) !== day) throw new IgnoreTick("Expired check: " + label);
    const { state, run } = await inspectEdition(api, market, day, null, provenFailures);
    console.log(label, state, run || "");
    if (state === "sent" || state === "notified") return;
    if (state === "uncertain") throw Error(label + ": inspect delivery receipt for GitHub run " + run);
    if (!submitted && state === "missing") {
      // Always pin the date. A delayed callback may request a notice only,
      // never an unrestricted manual delivery or another day's brief.
      if (scheduledDay(market, now()) !== day) throw new IgnoreTick("Expired check: " + label);
      // A POST timeout may follow an accepted dispatch. Never retry the POST blindly.
      await api("/actions/workflows/" + markets[market].workflow + "/dispatches", {
        ref: "main", inputs: { dry_run: false, edition_date: day },
      });
      submitted = true;
      // Extend only a late dispatch. At most seven waits and a single POST.
      lastPoll = Math.max(lastPoll, poll + 2);
      console.log(label, "requested one backup run");
    }
    if (poll < lastPoll) {
      requireBudget(MINUTE);
      await pause(MINUTE);
    }
  }
  throw Error(label + (submitted ? ": backup accepted, delivery still unconfirmed" :
    ": delivery still unconfirmed after 5 minutes without dispatch"));
}

// Keep provider payloads, credentials and unexpected exception text out of logs and alerts.
function diagnosis(error) {
  const message = String(error?.message ?? "");
  const http = /^GitHub (\d{3}) on /.exec(message);
  if (http) return (message.endsWith("/dispatches") ? "Backup dispatch" : "GitHub read") + " failed (HTTP " + http[1] + ")";
  const run = /GitHub run (\d+)\)?$/.exec(message)?.[1];
  if (message.startsWith("Expired delivery marker"))
    return "Expired or invalid delivery marker" + (run ? " for GitHub run " + run : "");
  if (message.includes("inspect delivery receipt"))
    return "Uncertain outcome, inspect delivery receipt" + (run ? " for GitHub run " + run : "");
  if (message.includes("backup accepted")) return "Backup accepted, delivery still unconfirmed";
  if (message.includes("unconfirmed")) return "Delivery still unconfirmed after five minutes, no backup submitted";
  if (message.includes("budget exhausted")) return "Inspection budget exhausted";
  if (message.startsWith("GitHub POST")) return "Backup dispatch outcome unknown after connection failure";
  if (message.startsWith("GitHub GET")) return "GitHub unavailable after two reads";
  if (message === "Missing GitHub settings") return message;
  return "Unable to verify delivery history";
}

const discordEditions = new Map(); // Best effort per isolate. Resend deduplicates across isolates.
export async function alertFailure(env, message, request = fetch, { market, day } = {}) {
  const options = {method:"POST", redirect:"error", signal:AbortSignal.timeout(10_000)};
  if (env.RESEND_API_KEY) {
    const to = env.EMAIL_TO?.trim();
    const from = env.EMAIL_FROM?.trim() || "Daily Brief Watchdog <onboarding@resend.dev>";
    if (!market || !day || !/^[^\s,;<>@]+@[^\s,;<>@]+$/.test(to ?? "") || /[\r\n]/.test(from))
      throw Error("Invalid Resend alert settings");
    const response = await request("https://api.resend.com/emails", {
      ...options,
      headers: {Authorization:"Bearer " + env.RESEND_API_KEY, "Content-Type":"application/json",
        "Idempotency-Key":"watchdog/" + env.GITHUB_REPOSITORY + "/" + market + "/" + day},
      body:JSON.stringify({from, to:[to], subject:"[Watchdog] " + market.toUpperCase() + " " + day +
        " | Delivery needs review", text:message}),
    });
    if (!response.ok) throw Error("Resend HTTP " + response.status);
    const result = await response.json();
    if (typeof result?.id !== "string" || !result.id.trim()) throw Error("Resend acceptance unconfirmed");
    return;
  }
  if (!env.ALERT_WEBHOOK_URL) return;
  const target = new URL(env.ALERT_WEBHOOK_URL);
  if (target.origin !== "https://discord.com" || !target.pathname.startsWith("/api/webhooks/"))
    throw Error("Invalid Discord alert webhook");
  if (market && discordEditions.get(market) === day) return;
  if (market) discordEditions.set(market, day);
  try {
    const response = await request(target, { ...options, headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ content: message, allowed_mentions: { parse: [] } }) });
    if (!response.ok) throw Error("Alert webhook returned HTTP " + response.status);
  } catch (error) {
    if (market) discordEditions.delete(market);
    throw error;
  }
}

export default {
  async scheduled(event, env, { now, pause } = {}) {
    if (env.ENABLE_SCHEDULED_DELIVERY !== "true" || env.GITHUB_REPOSITORY === "OWNER/REPO") return;
    try {
      await check(event, env, { now, pause });
    } catch (error) {
      // Stale triggers may overlap a schedule change. They must never page an operator.
      if (error instanceof IgnoreTick) { console.log(error.message); return; }
      const market = Object.keys(markets).find(key => markets[key].cron === event.cron);
      const day = editionDate(market, event.scheduledTime);
      const reason = diagnosis(error);
      const message = ["Daily Brief Watchdog", "Market: " + market.toUpperCase(), "Edition: " + day,
        "Reason: " + reason, "Check delivery receipts and provider logs before retrying."];
      if (/^[\w.-]+\/[\w.-]+$/.test(env.GITHUB_REPOSITORY ?? ""))
        message.push("https://github.com/" + env.GITHUB_REPOSITORY + "/actions/workflows/" + markets[market].workflow);
      console.error(market, day, reason);
      try {
        await alertFailure(env, message.join("\n"), fetch, { market, day });
      } catch (failure) {
        const channel = env.RESEND_API_KEY ? "Resend" : "Discord";
        const status = /^(?:Resend HTTP |Alert webhook returned HTTP )(\d{3})$/.exec(failure.message)?.[1];
        throw Error(reason + " | " + channel + " alert failed" + (status ? " (HTTP " + status + ")" : ""));
      }
      throw Error(reason);
    }
  },
};
