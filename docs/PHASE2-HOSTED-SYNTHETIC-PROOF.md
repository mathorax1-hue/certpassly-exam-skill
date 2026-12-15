# Hosted Phase 2 evidence-only tests

[Run 49572725974](https://github.com/mathorax1-hue/certpassly-exam-skill/actions/runs/49572725974) completed successfully. [Job output](https://github.com/mathorax1-hue/certpassly-exam-skill/actions/runs/49572725974/job/152642355143) confirmed both exact pins and counts:

- Evidence-only builder `88b20886d6735f774b6bac5da3389c151af22271`: **85 tests passed**.
- Integrated runner `e134528b8eec92f7d56764aae657749cecfe6258`: **210 tests ran; OK**.

Workflow `c4902ea3b497e8d60e46495528985a0555fff813` is on a dedicated review branch. It has no token permissions, private inputs, credentials, repository writes, or publishing. It fetches only the fixed public commits and runs their synthetic suites. No main branch or actual exam run was changed.

This proves the exact builder and runner contracts execute on GitHub-hosted Linux. It does not deploy the private production runner or authorize real exam admission. A real canary must read a private verified Phase 1 package, enforce independently proven approval, and verify the saved private Phase 2 handoff. It must not send real content through this public test workflow.
