---
title: Email
description: API reference for the email adapter ports and implementations.
---

# Email

The `email` adapter provides integration with email services for sending transactional and notification emails.

[Email tutorial](../../tutorials/adapters/email.md) · [`EmailConfig`](../configs.md#archipy.configs.config_template.EmailConfig)

## Ports

Abstract port interface defining the email adapter contract.

::: archipy.adapters.email.ports

## Adapters

Concrete email adapter implementing SMTP-based email sending with ArchiPy conventions.

::: archipy.adapters.email.adapters
