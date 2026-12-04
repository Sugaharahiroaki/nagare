"""外部サービスとの接続口（アダプター）。

業務処理（サービス層）は、ここで定義した「接続口」だけを呼び出します。
今回のデモでは、すべて Mock（疑似）実装を使い、外部へは一切送信しません。

本番化するときは、同じメソッドを持つ実装クラス（例：N8nSupplierOrderGateway）を
追加し、get_gateways() の登録を切り替えます。DEMO_MODE を False にするだけでは
外部送信は始まりません（実装クラスが存在しないため）。
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class GatewayResult:
    ok: bool
    message: str
    reference: str = ""
    is_demo: bool = True


class SupplierOrderGateway(ABC):
    """メーカーへの発注。"""

    @abstractmethod
    def submit(self, supplier_order) -> GatewayResult: ...


class CustomerNotifier(ABC):
    """お客様への通知（メール・LINE など）。"""

    @abstractmethod
    def send_order_received(self, order) -> GatewayResult: ...


class AccountingGateway(ABC):
    """会計ソフト・請求書送付。"""

    @abstractmethod
    def publish_invoice(self, invoice) -> GatewayResult: ...


class ShippingGateway(ABC):
    """配送会社。"""

    @abstractmethod
    def request_tracking(self, order) -> GatewayResult: ...


class MockSupplierOrderGateway(SupplierOrderGateway):
    def submit(self, supplier_order):
        return GatewayResult(True, "メーカー発注を疑似実行しました（実際の発注は行っていません）",
                             reference=f"DEMO-{supplier_order.number}")


class MockCustomerNotifier(CustomerNotifier):
    def send_order_received(self, order):
        return GatewayResult(True, "受付通知を疑似送信しました（実際の送信は行っていません）")


class MockAccountingGateway(AccountingGateway):
    def publish_invoice(self, invoice):
        return GatewayResult(True, "請求書を疑似発行しました（会計ソフト連携・送付は行っていません）")


class MockShippingGateway(ShippingGateway):
    def request_tracking(self, order):
        return GatewayResult(True, "配送情報を疑似更新しました", reference=f"DEMO-{order.pk:08d}")


@dataclass
class Gateways:
    supplier: SupplierOrderGateway
    notifier: CustomerNotifier
    accounting: AccountingGateway
    shipping: ShippingGateway


def get_gateways() -> Gateways:
    """現在使用する接続口を返す。デモ版では常に Mock。"""
    return Gateways(
        supplier=MockSupplierOrderGateway(),
        notifier=MockCustomerNotifier(),
        accounting=MockAccountingGateway(),
        shipping=MockShippingGateway(),
    )
