"""One exception hierarchy for the package.

The retriable/terminal split is load-bearing and will stay load-bearing all the way to
M6, where Temporal needs to know which failures are worth replaying. Getting this
distinction into the codebase at M0 costs nothing; retrofitting it later costs a lot.

  RetriableError -- the same call might succeed if you run it again.
                    Rate limits, timeouts, a provider 503, a dropped connection.

  TerminalError  -- running it again will fail the same way.
                    A malformed request, an unknown model, a schema violation.
"""


class SentinelError(Exception):
    """Root of everything this package raises."""


class RetriableError(SentinelError):
    """Transient. Safe to attempt again, ideally with backoff."""


class TerminalError(SentinelError):
    """Permanent for this input. Retrying is a waste of time and money."""
