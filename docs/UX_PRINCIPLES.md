# Wyrd UX Principles

Wyrd must work for people who want to mod Skyrim but do not know how Wyrd, Steam, Proton, MO2, SKSE, or the Windows compatibility layer work.

## Product promise

**Wyrd handles the complexity. The user makes the decisions that matter.**

Do not require users to understand an internal mechanism to complete an ordinary task safely.

## User-facing operation contract

For every consequential operation, make these points clear before or after the action:

1. **What happened?** Use the user's language before exposing internal terminology.
2. **What will Wyrd do?** Explain the scope of the proposed change.
3. **What will not change?** State important protected data or components where relevant.
4. **What changed?** On completion or failure, distinguish completed, unchanged, and partially completed work.
5. **What next?** Give one concrete recovery or continuation step.

## Confirmation rules

Ask before operations that install, replace, remove, restore, downgrade, or modify game configuration.

A confirmation must identify:
- the target being changed;
- the reason for the change;
- the important side effects and protected data;
- the safe No/Cancel outcome.

Do not ask for confirmation for read-only checks. Do not silently turn a check into a repair.

## Error and progress rules

- Never leave the user with only an internal exception or a technical error code.
- State whether Wyrd changed anything. If a transaction partially changed state, say so plainly and identify the recovery path.
- Provide a next step that a non-technical user can follow.
- Long-running work must show that it is running and provide meaningful progress or stage updates.
- A disabled action should explain why it is unavailable; prefer an actionable explanation over a dead button.

## Progressive disclosure

- **Default experience:** plain-language status, safe choices, guided next steps.
- **Advanced details:** paths, runtime versions, registry values, Proton mappings, ownership manifests, logs and diagnostics remain available when useful.
- Do not hide consequential information. Hide implementation details that do not help the user decide.

## Regression-test expectations

For each user-visible workflow, test more than its happy path:

- successful operation;
- refusal or cancellation leaves protected state unchanged;
- missing prerequisites explain what the user can do;
- failure explains whether changes were made and how to recover;
- progress/completion state is visible for long-running work;
- technical diagnostics remain available without being the only explanation.

New feature reviews should include a scenario where the user does not know the underlying technology and must still be able to make a safe decision.
