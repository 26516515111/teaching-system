# Project Agent Dispatch Rules

- Every `spawn_agent` call must explicitly include the `agent_type` field. Do not rely on the default role implicitly.
- If an Agent invocation fails or returns an execution/role error, report the failure to the main conversation with the original task boundary, completed work, exact error, recommended `agent_type`, complete redispatch message, and acceptance checks. The main conversation must perform the redispatch.
- A fallback `default` Agent may structure and return invocation failures after it has been created, but it cannot intercept a failed `spawn_agent` call. The main conversation remains responsible for retrying invocation-level failures.
