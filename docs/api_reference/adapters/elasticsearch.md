---
title: Elasticsearch
description: API reference for the Elasticsearch adapter ports and implementations.
---

# Elasticsearch

The `elasticsearch` adapter provides integration with Elasticsearch for full-text search, document indexing, and
analytics queries.

[Elasticsearch tutorial](../../tutorials/adapters/elasticsearch.md) · [`ElasticsearchConfig`](../configs.md#archipy.configs.config_template.ElasticsearchConfig)
· [Search patterns](../../tutorials/adapters/elasticsearch_patterns.md)

## Ports

Abstract port interface defining the Elasticsearch adapter contract.

::: archipy.adapters.elasticsearch.ports

## Adapters

Concrete Elasticsearch adapter implementing index management, document CRUD, and search operations.

::: archipy.adapters.elasticsearch.adapters
