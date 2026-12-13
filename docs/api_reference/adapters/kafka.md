---
title: Kafka
description: API reference for the Kafka adapter ports and implementations.
---

# Kafka

Kafka has a synchronous admin client and separate producer and consumer classes for each execution mode.

| Class                       | Mode  | Port                     |
|-----------------------------|-------|--------------------------|
| `KafkaAdminAdapter`         | sync  | `KafkaAdminPort`         |
| `KafkaProducerAdapter`      | sync  | `KafkaProducerPort`      |
| `KafkaConsumerAdapter`      | sync  | `KafkaConsumerPort`      |
| `AsyncKafkaProducerAdapter` | async | `AsyncKafkaProducerPort` |
| `AsyncKafkaConsumerAdapter` | async | `AsyncKafkaConsumerPort` |

[Kafka tutorial](../../tutorials/adapters/kafka.md) · [`KafkaConfig`](../configs.md#archipy.configs.config_template.KafkaConfig)

## Ports

Abstract port interfaces defining the Kafka adapter contracts for sync and async message
production and consumption.

::: archipy.adapters.kafka.ports

## Adapters

Concrete Kafka adapter implementations for both sync and async producer/consumer patterns,
built on `confluent_kafka` and `confluent_kafka.aio`.

::: archipy.adapters.kafka.adapters
