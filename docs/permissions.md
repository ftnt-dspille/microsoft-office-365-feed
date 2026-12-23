# Permissions per operation: Microsoft Office 365 Feed (v2)

Each row is derived from the requests this operation makes (recorded against a real tenant, see `tests/mockpack`) matched to Microsoft's published endpoint-to-permission map. Admin consent is required for application permissions.

| Operation | Calls | Application permission (client credentials) | Delegated permission |
|---|---|---|---|
| Fetch Indicators (`fetch_indicator`) | `GET /version/worldwide`<br>`GET /endpoints/worldwide` | none: the endpoints web service is public and the connector sends no credentials | n/a |
| Execute API Request (`execute_api_request`) | `GET /endpoints/worldwide`<br>`GET /version/worldwide` | none: the endpoints web service is public and the connector sends no credentials | n/a |

Bold permissions are the least privileged Microsoft lists for that call; any other permission listed beside it also works. Grant the narrowest set for the operations you use, then give admin consent.
