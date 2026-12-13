---
title: Vault
description: API reference for the HashiCorp Vault adapter ports and adapters.
---

# Vault

The `vault` adapter provides integration with HashiCorp Vault for KV v2 secrets, dynamic
credential leases, and transit encryption.

[Vault tutorial](../../tutorials/adapters/vault.md) · [`VaultConfig`](../configs.md#archipy.configs.config_template.VaultConfig)

## Ports

Abstract port interface defining the Vault adapter contract.

::: archipy.adapters.vault.ports

## Adapters

Concrete Vault adapter wrapping **hvac** with ArchiPy conventions.

::: archipy.adapters.vault.adapters
