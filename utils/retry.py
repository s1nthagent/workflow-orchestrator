"""
Retry logic with exponential backoff + jitter.
Learned from production experience: naive retries hammer APIs; jitter prevents thundering herds.
"""
from __future__ import annotations
import functools
import random
import time
from typing import Callable, Tuple, Type

from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
    before_sleep_log,
    RetryCallState,
)
import logging

logger = logging.getLogger(__name__)


def with_retry(
    max_attempts: int = 3,
    base_delay: float = 2.0,
    max_delay: float = 60.0,
    exceptions: Tuple[Type[Exception], ...] = (Exception,),
):
    """
    Decorator factory for retry with exponential backoff + jitter.
    
    Args:
        max_attempts: Maximum number of attempts
        base_delay: Starting delay in seconds
        max_delay: Maximum delay between retries
        exceptions: Exception types to retry on
    
    Production note: We learned from running 7+ concurrent agents that
    uncoordinated retries can cascade and cause API rate limit storms.
    Jitter spreads the load naturally.
    """
    def decorator(func: Callable) -> Callable:
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            attempt = 0
            last_exc = None
            
            while attempt < max_attempts:
                try:
                    return func(*args, **kwargs)
                except exceptions as e:
                    attempt += 1
                    last_exc = e
                    
                    if attempt >= max_attempts:
                        logger.error(f"[retry] {func.__name__} failed after {max_attempts} attempts: {e}")
                        raise
                    
                    # Exponential backoff with full jitter
                    delay = min(base_delay * (2 ** (attempt - 1)), max_delay)
                    jitter = random.uniform(0, delay * 0.2)  # ±20% jitter
                    sleep_time = delay + jitter
                    
                    logger.warning(
                        f"[retry] {func.__name__} attempt {attempt}/{max_attempts} failed: {e}. "
                        f"Retrying in {sleep_time:.1f}s..."
                    )
                    time.sleep(sleep_time)
            
            raise last_exc
        return wrapper
    return decorator


class RetryConfig:
    """Centralized retry configuration extracted from workflow config."""
    
    def __init__(self, max_attempts: int = 3, base_delay: float = 2.0):
        self.max_attempts = max_attempts
        self.base_delay = base_delay
    
    def execute(self, func: Callable, *args, **kwargs):
        """Execute a callable with this retry config."""
        decorated = with_retry(
            max_attempts=self.max_attempts,
            base_delay=self.base_delay,
        )(func)
        return decorated(*args, **kwargs)
    
    def sleep_between(self, attempt: int) -> float:
        """Calculate sleep time for a given attempt number."""
        delay = min(self.base_delay * (2 ** attempt), 60.0)
        jitter = random.uniform(0, delay * 0.2)
        return delay + jitter
