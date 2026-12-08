from enum import StrEnum


class JobStatus(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"


class JobKind(StrEnum):
    SYNC = "SYNC"
    SIMULATOR = "SIMULATOR"


class Scenario(StrEnum):
    FLASH_SALE = "FLASH_SALE"
    RESTOCK = "RESTOCK"
    AD_BURN = "AD_BURN"
    FEE_AND_OFFER = "FEE_AND_OFFER"
    RESET = "RESET"


ACTIVE = (JobStatus.PENDING, JobStatus.RUNNING)
COMPLETED = (JobStatus.SUCCEEDED, JobStatus.PARTIAL)
MAX_ATTEMPTS = 3
LEASE_SECONDS = 60
HEARTBEAT_SECONDS = 15
