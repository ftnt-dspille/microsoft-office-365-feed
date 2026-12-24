---
title: "Microsoft Office 365 Feed (v2): evidence"
weight: 1
---

The Office 365 Feed connector syncs allow-list indicators. Its incremental
indicator pull playbook ran in the up-to-date branch, so no new indicators are
claimed. The wizard row and the run are the feed's ingest-side evidence.

The connector's Configurations tab with the Office 365 Feed Lab v2 configuration
selected.

<!-- step: ev01-01-configuration -->
![o365-feed-01-configuration](o365-feed-01-configuration.png?height=600px)

The Data Ingestion row for the allow-list sync collection, with the wizard link
and the schedule state.

<!-- step: ev01-02-ingestion -->
![o365-feed-02-ingestion](o365-feed-02-ingestion.png?height=600px)

The Office 365 feed - Incremental indicator pull run, FINISHED, from the
executed logs.

<!-- step: ev01-04-usecase-run -->
![o365-feed-04-usecase-run](o365-feed-04-usecase-run.png?height=600px)

The OUTPUT pane of the Fetch Indicators step, the live feed response at the
run's watermark.

<!-- step: ev01-05-step-output -->
![o365-feed-05-step-output](o365-feed-05-step-output.png?height=600px)
