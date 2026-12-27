# Builder parity regression notes, 27 December 2026

Baseline 2b9173ee515efc1722445bf0ee8e24cd080a2222.

- H5B-021. Synthetic handoffs could queue drafts without a domain or canonical version. ID-only export checks also accepted incomplete documents. The adapter now preserves metadata in pinned artifacts and admission and document export apply the site policy. Old incomplete handoffs remain blocked. Reproduce with `python -m pytest -q tests/test_phase2_admit.py tests/test_builder_parity.py tests/test_t183_builder_strict_gate.py`.
- HARD-SIGNING-075 and HARD-SIGNING-076. A matching saved key and a single editorial acceptance could each clear their respective gate with one signature and no AI audit. Phase 3 now requires independent agreement on all verified selections. Phase 4 stores separately signed passes per draft and editor. Both verify signed evidence logs on readback. Reproduce with `python -m pytest -q tests/test_phase3_verifier.py tests/test_phase4_writer.py`.

Synthetic regressions pass locally. Deployment, production worker independence, protected log retention and authenticated private readback remain unverified.
