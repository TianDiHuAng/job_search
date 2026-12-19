# Final Fix Wave — M4 Matching (I1, #1, #2)

**Status:** COMPLETE
**Branch/worktree:** `m4-matching-engine` @ `E:\ai_project\something\.worktrees\jobpilot-m4`
**Base commit:** `6883c1c` (`docs(matching): document M4 matching and reports`)
**Scope:** single final-review fix wave for all three M4 findings, TDD, no subagents.
Frontend untouched (it renders `reasons` generically; no code change needed).

## Findings fixed

### I1 (IMPORTANT) — hybrid report headline contradicted the blended score

`backend/app/matching/engine.py` hybrid branch previously kept
`dimensions=rules.dimensions` **and** reused `rules.reasons` verbatim, whose first
entry is `综合匹配得分 {rules_score}`. But `report.score` is the blend
`round(0.5*rules + 0.5*llm)`, so the headline/dimension narrative contradicted the
reported score (and could flip the verdict).

Fix, in the hybrid branch only:
- Drop the stale rules headline (filter any reason starting with `综合匹配得分`).
- Lead with a fresh, honest headline that states the blended score and its
  composition: `综合评分 {blended}（0.5×规则 {rules_score} + 0.5×AI {llm_score}）`.
- Add a reason line `各维度分为规则评分，仅综合分与建议经 AI 复核` so the
  rules-derived dimension breakdown is labelled honestly.
- Reasons remain bounded and de-duplicated (still funnelled through `_merge(...,
  MAX_REASONS)`).
- Dimensions remain rules-derived per the design; the pure-rules path is unchanged.

### #1 (FIX-NOW) — skills denominator diluted by the free-text summary

`backend/app/matching/rules.py::_score_skills` built `resume_text` from
headline + summary + skills and divided skills coverage by `len(resume_tokens)`.
A verbose summary diluted the score, and a headline-only resume with no skills
could score 100.

Fix:
- Denominator is now the resume's **skill/keyword** vocabulary only
  (`skill_tokens = set(_tokens(" ".join(_resume_skill_phrases(...))))`), never the
  free-text summary.
- If there is no skills list (`not skill_tokens`) the skills dimension is
  **neutral** (`score=None`, `简历缺少可用于技能匹配的技能/关键词信息`) rather than a
  misleading headline-derived 100.
- `matched_skills` still = resume skill/keyword phrases present in the job.
- The full resume text is still used (a) to decide genuinely-missing job tokens
  and (b) to suppress CJK boundary-noise bigrams — so disjoint->weak and the CJK
  fixture strong behaviour are preserved.

### #2 (FIX-NOW) — README overstated the fallback warning

`README.md` M4 section previously said an unusable config yields "one bounded
warning reason". An empty/absent config actually skips the LLM silently
(`engine="rules"`, **no** warning); only an attempted-but-failing config adds the
warning. Reworded precisely. The `engine.py` module docstring was tightened to
match.

## TDD

New tests were added first and observed failing (red), then implemented:
- `tests/test_matching_rules.py::test_skills_score_is_not_diluted_by_a_long_summary`
  — identical skills + a long unrelated summary yields the **same** skills score
  and overall score as an empty summary.
- `tests/test_matching_rules.py::test_headline_only_resume_without_skills_is_not_false_strong`
  — headline-only, no skills -> `skills.score is None`, verdict not strong.
- `tests/test_matching_llm.py::test_hybrid_reasons_reflect_blended_score_and_label_dimensions`
  — `reasons[0]` reflects the blended score, contains the `0.5`/`0.5`
  composition, no `综合匹配得分` headline survives, a reason notes dimensions are
  rules-based, and reasons stay bounded/de-duplicated.
- `tests/test_matching_llm.py::test_pure_rules_reasons_keep_the_original_headline`
  — the pure-rules path is byte-for-byte unchanged (`reasons == rules.reasons`,
  first reason `综合匹配得分 {rules.score}`).

## Verification (venv `E:\ai_project\something\jobpilot\backend\.venv\Scripts\python.exe`, from `backend/`)

- Focused — `pytest tests/test_matching_rules.py tests/test_matching_llm.py
  tests/test_matching_api.py tests/test_matching_contract.py -q` →
  **79 passed in 13.51s**
- Full backend — `pytest tests -q` → **301 passed in 64.21s** (was 297; +4 new).
- `git diff --check` → clean (exit 0).
- Frontend: not run (unchanged; rendering of `reasons` is generic).

## Concerns / notes

- The skills dimension is now deliberately **neutral** when a resume has no
  `skills` list (documented behaviour): a headline alone no longer produces a
  skills score. This is the intended #1 requirement, but callers relying on a
  headline-only resume to score skills should be aware.
- Dimensions remain rules-derived in hybrid mode by design; the new reason line
  makes that explicit rather than silently inconsistent.
- `.superpowers/` is gitignored; this report lives at the worktree root (matching
  the `task-1-fix-report.md` precedent) so it is tracked with the fix commit.
