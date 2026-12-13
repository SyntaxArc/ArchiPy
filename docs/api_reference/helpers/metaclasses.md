---
title: Metaclasses
description: API reference for ArchiPy helper metaclasses.
---

# Metaclasses

The `helpers/metaclasses` subpackage provides Python metaclass implementations for structural patterns such as the
singleton, giving classes framework-level behavioral guarantees.

[Metaclass examples](../../tutorials/helpers/metaclasses.md)

## Singleton

`Singleton` reuses one instance per class by default. A class that defines `_singleton_key` gets one instance per
key. Construction is thread-safe by default.

::: archipy.helpers.metaclasses.singleton
