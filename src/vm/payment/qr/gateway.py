"""QRコード決済のインタフェース（検証機では未使用・後回し）.

本格機で決済事業者ごとのアダプタを実装する。冪等キー（merchant_payment_id）で二重決済を防ぎ、
タイムアウト時は get_status で照会してから cancel する。QRの内容はログに残さない。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum


class PaymentStatus(Enum):
    PENDING = "pending"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELED = "canceled"


@dataclass(frozen=True)
class PaymentResult:
    merchant_payment_id: str
    status: PaymentStatus
    amount: int


class PaymentGateway(ABC):
    @abstractmethod
    def create(self, merchant_payment_id: str, amount: int, user_code: str) -> PaymentResult: ...

    @abstractmethod
    def get_status(self, merchant_payment_id: str) -> PaymentResult: ...

    @abstractmethod
    def cancel(self, merchant_payment_id: str) -> PaymentResult: ...

    @abstractmethod
    def refund(self, merchant_payment_id: str, amount: int) -> PaymentResult: ...
