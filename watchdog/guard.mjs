import { appendFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { editionDate, github, inspectEdition, markets, inWindow, manualDay, scheduledDay, marker, markerRun } from "./github.mjs";

export async function guard(api, { market, id, ref, requested, recoverRunId = "", dryRun }, now = Date.now()) {
  if (!Object.hasOwn(markets, market) || ref !== "refs/heads/main" || !Number.isSafeInteger(id) || id < 1)
    throw Error("Live delivery requires the market workflow on main");
  const run = await api("/actions/runs/" + id);
  if (!["schedule", "workflow_dispatch"].includes(run.event)) throw Error("Unexpected delivery event");
  const recovery = Number(recoverRunId);
  if (recoverRunId !== "" && (market !== "weekly" || run.event !== "workflow_dispatch" || requested ||
      dryRun !== false || typeof recoverRunId !== "string" || !/^[1-9]\d*$/.test(recoverRunId) ||
      !Number.isSafeInteger(recovery) || run.id !== id || recovery === id))
    throw Error("Recovery requires a new undated weekly manual delivery and a valid failed run ID");
  const automatic = run.event === "schedule" || Boolean(requested);
  const day = automatic ? scheduledDay(market, run.created_at) : manualDay(market, run.created_at);
  // A manual digest's Sunday label can differ from the date on which it was requested.
  const executionDay = automatic ? day : editionDate(market, run.created_at);
  if ((requested && requested !== day) ||
      ((!automatic || run.run_attempt > 1) && executionDay !== editionDate(market, now)))
    throw Error("Edition date mismatch or expired run: " + day);
  const late = automatic && !inWindow(market, day, now);
  if (late && (await markerRun(api, marker(market, day, "late-sent")) ||
               await markerRun(api, marker(market, day, "late-attempt")))) return { day, send: false };
  const { state, run: previous } = market === "weekly"
    ? await (await import("./weekly-guard.mjs")).inspectWeekly(api, day, run, recovery, now)
    : await inspectEdition(api, market, day, id);
  if (!["sent", "missing"].includes(state))
    throw Error("Delivery may already have started; check GitHub run " + previous);
  if (state === "sent") return { day, send: false };
  return late ? { day, send: false, late: true } : { day, send: true };
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const env = process.env;
  // The job sets this binding from the repository context, never from inputs.
  if (env.FIRSTTAPE_REPOSITORY !== env.GITHUB_REPOSITORY || !env.GITHUB_REPOSITORY)
    throw Error("Repository context mismatch");
  const { day, send, late = false } = await guard(github(env.GITHUB_REPOSITORY, env.GH_TOKEN), {
    recoverRunId: env.RECOVER_RUN_ID ?? "", dryRun: env.DRY_RUN !== "false",
    market: env.MARKET, id: Number(env.GITHUB_RUN_ID), ref: env.GITHUB_REF, requested: env.REQUESTED_DATE,
  });
  console.log(env.MARKET, day, send ? "ready to reserve delivery" : late ? "deadline missed" : "already handled");
  if (send || late) writeFileSync(join(env.RUNNER_TEMP, "delivery.json"), JSON.stringify({
    market: env.MARKET, date: day, run_id: env.GITHUB_RUN_ID, attempt: env.GITHUB_RUN_ATTEMPT,
  }));
  appendFileSync(env.GITHUB_OUTPUT, "day=" + day + "\nsend=" + send + "\nlate=" + late + "\n");
}
