# Security

ArchVault is a reference implementation with synthetic data. Do not use it as-is for production secrets or regulated data.

Report a vulnerability through a private GitHub security advisory on this repository. Do not open a public issue for a vulnerability.

Known, documented gaps: the prompt-injection filter is pattern-based. Paraphrased and encoded instructions pass it (red-team cases RT-09, RT-10, RT-34). See `reports/redteam.md`.
