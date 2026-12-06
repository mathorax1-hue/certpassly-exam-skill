# W-CLAIM-01 - Claim only after certification

A worker may claim a real task only after it passes the onboarding
drill at the current rules version. Claims live in
exams/<code>/review/claims.json with claimed_by and claimed_at.
Never claim a task another worker claimed. A claim expires after
2 hours without a heartbeat. Write a heartbeat with
scripts/worker_state.py while work is in progress.
