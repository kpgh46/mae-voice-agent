# Sloane Voice Agent — Definition of Done (Production Go-Live)

What "done" means for putting Sloane into production — answering real calls from Quinn against
live TMS data — and what's left to get there. Companion to `Handoff.md` (the deployment how-to).

**Milestone:** production go-live. **Status as of:** Aug 11, 2026.

---

## Where things stand

- **App** — deployed to Azure Container Apps.
- **Voice model** — OpenAI-direct only; Azure AI Foundry not yet implemented.
- **TMS data** — mock only; the internal REST API that replaces the Azure Function is in development.
- **Telephony** — no Twilio number yet; self-test via mic-caller works.
- **Sign-offs** — Customer Service hasn't reviewed the script yet.
- **Ops/security** — App Insights not wired; TMS security posture needs re-approval (see Risks).

---

## Definition of done

Go-live is authorized when every item below is met.

**Voice model (Foundry)**
- [ ] App runs on Azure AI Foundry, not OpenAI-direct, verified live (auth, URL, deployments, session config, event names). See `Handoff.md` §6.
- [ ] Realtime + Whisper deployments exist; auth via Managed Identity or Key Vault key (no plaintext).

**TMS data (internal REST API)**
- [ ] API built, deployed, and reachable from the app.
- [ ] App repointed off the Azure Function; response mapped to what `tms.py` expects.
- [ ] A real lookup succeeds end-to-end, and the branch logic (pending / no-freight / transfer / ambiguous / not-found) is validated on real data.

**Telephony (Twilio + Quinn)**
- [ ] Production Twilio number provisioned; webhook wired; signature validation on.
- [ ] Transfer target set to the real agent queue; Quinn completes every outcome on a real call.

**Sign-off (Customer Service)**
- [ ] Customer Service approves the script, each outcome's wording, and the transfer routing.

**Ops, security, observability**
- [ ] Min replicas ≥ 1; all secrets in Key Vault; container non-root.
- [ ] TMS-access security posture signed off now that the Azure Function is gone (see Risks).
- [ ] Application Insights attached; live-call logs visible.
- [ ] Failure alert emitted; transcripts write to Blob Storage; tested rollback.

**Final gate**
- [ ] `pytest` and the eval suite pass against the production model + real TMS.
- [ ] Readiness review with all teams; go/no-go recorded with a named owner.

---

## What needs to happen

Sequenced by dependency; several run in parallel. The mic-caller path lets the voice conversation
progress before the Foundry and TMS-API work lands. Fill in owners and dates.

| # | Workstream | Team(s) | Owner | Target | Status |
|---|---|---|---|---|---|
| 0 | Self-test via mic-caller (mock TMS) | Dev, Customer Service | | | In progress |
| 1 | Foundry implementation + deployments | Dev, Core Infra | | | Not started |
| 2 | Internal TMS API + repoint + branch validation | API dev, Core Infra, Customer Service | | | Not started |
| 3 | Twilio number + real Quinn calls | Twilio admin, Dev, Customer Service | | | Not started |
| 4 | Production hardening (replicas, App Insights, secrets, rollback) | Dev, Core Infra | | | Not started |
| 5 | Readiness review + go/no-go | All teams | | | Not started |

---

## Risks & open decisions

1. **TMS security posture changed.** The Azure Function kept DB credentials off the internet-facing app. Its replacement must stay narrow and read-only, with a tightly scoped credential — needs explicit Security + Core Infra sign-off, not an implicit swap.
2. **The internal TMS API gates everything downstream.** Real-data testing, branch validation, and CS sign-off can't finish until it exists. Lock its response schema early so the `tms.py` mapping can proceed in parallel.
3. **Foundry can only be validated live.** Provision the deployment early to unblock the voice-model work.
4. **WebSocket drop ends the call.** Decide if that's acceptable for go-live or if reconnect is required.
5. **Four teams must move together** — API dev, Core Infra, Customer Service, Twilio admin. Name an accountable owner per workstream up front.
