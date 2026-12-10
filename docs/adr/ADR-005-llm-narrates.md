# ADR-005 — LLM narrates only, never computes

- **Status:** Accepted
- **Date:** 2026-10-21
- **Deciders:** SE2026-T07 — Entropy

## Context

An LLM writes readable summaries but cannot be trusted to compute metrics or select findings itself. The product needs verifiable numbers and must never create the impression that "the AI invented the numbers".

## Decision

- Metrics, rules, priority, and evidence come from deterministic code.
- The LLM receives filtered facts only and writes narrative.
- Every summary sentence carries a citation to a field/finding.
- A validator checks that numbers in the output match the facts; on mismatch, fall back to a template without the LLM.
- On missing data, the LLM must refuse via template. Never guess.
- Q&A on facts is a stretch goal for S5, with its own endpoint/tool allowlist and eval. It is not part of the MVP.

## Consequences

- Summary quality depends on fact quality.
- Minimum 20 LLM eval cases required: grounded, refusal, prompt injection, invented numbers.
- The LLM can be switched off; dashboard and bullet summaries still work.
- The LLM is never used to score, rank, or evaluate people.
