# Security Policy

## Reporting a Vulnerability

If you discover a security vulnerability in Nipuna AI, please **do not** open a public GitHub issue.

Instead, email **security@nipunaai.in** with:
- A clear description of the vulnerability and potential impact
- Steps to reproduce or a minimal proof-of-concept
- Any affected endpoints, services, or integration providers

We will acknowledge receipt within 48 hours and coordinate a fix before public disclosure.

## Security Practices in This Repository
- Never commit `.env` files, API keys, Clerk secrets, encryption keys, or database dumps.
- All third-party integration credentials are encrypted at rest via `ENCRYPTION_KEY` (`app/utils/encryption.py`).
- Multi-tenant queries must always be scoped by `org_id`.
- Tally / GSTN SQL tool calls are validated through `app/services/ai/sql_validator.py`.
