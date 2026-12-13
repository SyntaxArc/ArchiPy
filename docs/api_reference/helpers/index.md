---
title: Helpers
description: Overview of ArchiPy helper utilities including decorators, interceptors, metaclasses, and utils.
---

# Helpers

Import general-purpose decorators from `archipy.helpers.decorators`. Utility classes live in individual
modules such as `archipy.helpers.utils.app_utils`. See [helper tutorials](../../tutorials/helpers/index.md)
for examples and required extras.

## Submodules

| Submodule                       | Description                                                                 |
|---------------------------------|-----------------------------------------------------------------------------|
| [Decorators](decorators.md)     | Function and class decorators for retry, caching, timing, tracing, and more |
| [Errors](errors.md)             | Error capture, validation formatting and FastAPI / gRPC error handling     |
| [Interceptors](interceptors.md) | gRPC client and server bases and Redis-backed rate limiting                         |
| [Metaclasses](metaclasses.md)   | Python metaclass utilities                                                  |
| [Utils](utils.md)               | General-purpose utility classes for common operations                       |

## Source Code

📁 Location: `archipy/helpers/`

🔗 [Browse Source](https://github.com/SyntaxArc/ArchiPy/tree/master/archipy/helpers)

## API Stability

| Component    | Status    | Notes            |
|--------------|-----------|------------------|
| Decorators   | 🟢 Stable | Production-ready |
| Interceptors | 🟢 Stable | Production-ready |
| Metaclasses  | 🟢 Stable | Production-ready |
| Utils        | 🟢 Stable | Production-ready |
