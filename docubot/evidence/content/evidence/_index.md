---
title: "Microsoft Office 365 Feed (v2): evidence"
weight: 1
---

The Office 365 Feed connector syncs allow-list indicators. The incremental
indicator pull playbook fetches the ones that changed. The playbook run on this
page used a mock Microsoft service, not a real tenant.

The connector's Configurations tab with the Office 365 Feed Lab v2 configuration
selected.

<!-- step: ev01-01-configuration -->
![o365-feed-01-configuration](o365-feed-01-configuration.png?height=600px)

The Data Ingestion row for the allow-list sync collection, with the wizard link
and the schedule state.

<!-- step: ev01-02-ingestion -->
![o365-feed-02-ingestion](o365-feed-02-ingestion.png?height=600px)

The Office 365 feed - Incremental indicator pull run, FINISHED, against a mock
Microsoft service. It fetched indicators.

<!-- step: ev01-04-usecase-run -->
![o365-feed-04-usecase-run](o365-feed-04-usecase-run.png?height=600px)

The OUTPUT pane of the Fetch Indicators step, the feed response from the mock
service.

<!-- step: ev01-05-step-output -->
![o365-feed-05-step-output](o365-feed-05-step-output.png?height=600px)
