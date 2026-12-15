"""Read-only Alpha Memory Gateway composition for isolated lab use."""
from alpha_memory_identity import IdentityError, create_trusted_context, validate_search_request
from alpha_memory_registry import AuthorizationRegistry


class MemoryGatewayError(RuntimeError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


class AlphaMemoryGateway:
    """Compose trusted identity, ACL registry and fixed memory adapter."""
    def __init__(self, *, registry: AuthorizationRegistry, adapter, session_store=None):
        if not isinstance(registry, AuthorizationRegistry):
            raise TypeError("registry must be an AuthorizationRegistry")
        if not callable(getattr(adapter, "call", None)):
            raise TypeError("adapter must expose call()")
        self.registry = registry
        self.adapter = adapter
        self.session_store = session_store

    def search(self, *, principal, payload):
        try:
            context = create_trusted_context(principal)
            request = validate_search_request(payload)
        except IdentityError as exc:
            raise MemoryGatewayError(str(exc)) from exc

        if context.authn_method == "session":
            if self.session_store is None or context.session_id is None:
                raise MemoryGatewayError("AUTHENTICATION_REQUIRED")
            session_lease = {
                "principal_id": context.principal_id,
                "session_id": context.session_id,
                "session_epoch": context.session_epoch,
                "audience": context.audience,
                "expires_at": context.expires_at,
            }
        else:
            session_lease = None

        # Snapshot authorization, release SQLite, dispatch, then revalidate.
        try:
            decision, lease = self.registry.authorize_search_lease(
                principal_id=context.principal_id,
                project_ref=request.project_ref,
            )
            if not decision.allowed or not decision.canonical_project_id or lease is None:
                raise MemoryGatewayError(decision.reason)
            try:
                result = self.adapter.call(
                    "search",
                    project_id=decision.canonical_project_id,
                    query=request.query,
                    limit=request.limit,
                )
            except Exception as exc:
                raise MemoryGatewayError("MEMORY_UNAVAILABLE") from exc
            try:
                still_authorized = self.registry.validate_search_lease(lease)
            except Exception as exc:
                raise MemoryGatewayError("AUTHORIZATION_UNAVAILABLE") from exc
            if not still_authorized:
                raise MemoryGatewayError("AUTHORIZATION_REVOKED")
            if session_lease is not None:
                try:
                    session_valid = self.session_store.validate_session_lease(**session_lease)
                except Exception as exc:
                    raise MemoryGatewayError("AUTHENTICATION_UNAVAILABLE") from exc
                if not session_valid:
                    raise MemoryGatewayError("SESSION_REVOKED")
            return result
        except MemoryGatewayError:
            raise
        except Exception as exc:
            raise MemoryGatewayError("AUTHORIZATION_UNAVAILABLE") from exc
