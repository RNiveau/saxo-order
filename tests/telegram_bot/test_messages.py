from datetime import date, datetime
from decimal import Decimal

from telegram_bot import messages
from telegram_bot.reader import PARIS

TODAY = date(2026, 12, 30)


def _at(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, 30, hour, minute, tzinfo=PARIS)


class TestWorkflows:
    def test_one_line_per_workflow_and_direction(self, make_order):
        text = messages.workflows(
            [
                make_order(_at(14, 31), order_price=Decimal("19900.0")),
                make_order(_at(9, 1), order_price=Decimal("19850.5")),
                make_order(_at(11, 1), order_direction="SELL"),
            ],
            TODAY,
        )

        assert text.split("\n") == [
            "⚙️ Workflows déclenchés le 30/12/2026 (3 déclenchements)",
            "• DAX breakout : Achat 2 x DAX.I à 19900, "
            "2 fois, de 09:01 à 14:31",
            "• DAX breakout : Vente 2 x DAX.I à 19850.5, 1 fois à 11:01",
        ]

    def test_large_quantity_is_not_in_scientific_notation(self, make_order):
        text = messages.workflows(
            [make_order(order_quantity=Decimal("100"))], TODAY
        )

        assert "Achat 100 x DAX.I" in text

    def test_dry_run_is_marked(self, make_order):
        real = make_order(_at(9))
        dry = make_order(_at(10), dry_run=True)

        assert "[dry run]" in messages.workflows([dry], TODAY)
        assert "[dry run : 1 sur 2]" in messages.workflows([real, dry], TODAY)
        assert "dry run" not in messages.workflows([real], TODAY)

    def test_order_recorded_before_the_dry_run_flag(self, make_order):
        order = make_order()
        del order["dry_run"]

        assert "dry run" not in messages.workflows([order], TODAY)

    def test_no_trigger(self):
        assert (
            messages.workflows([], TODAY)
            == "Aucun workflow déclenché aujourd'hui (30/12/2026)."
        )

    def test_oldest_triggers_are_dropped_and_counted(self, make_order):
        orders = [
            make_order(
                _at(8 + i // 60, i % 60),
                workflow_id=f"w{i}",
                workflow_name=f"workflow-{i:03} 🚀",
            )
            for i in range(120)
        ]

        text = messages.workflows(orders, TODAY)

        kept = text.count("•")
        assert messages.telegram_length(text) <= 4096
        assert messages.telegram_length(text) > 3900
        assert "(120 déclenchements)" in text
        assert "workflow-119" in text
        assert "workflow-000" not in text
        assert f"{120 - kept} lignes ({120 - kept} déclenchements)" in text


class TestBrief:
    def test_brief_of_the_day(self, make_asset, make_digest):
        text = messages.brief(
            make_digest(
                assets=[
                    make_asset("Sanofi", "high", 2, "double top"),
                    make_asset("Kering", "watch", 3),
                    make_asset("Accor", "high", 1, "touche\nla MM50"),
                    make_asset("Vinci", "noise"),
                ]
            ),
            TODAY,
        )

        assert text.split("\n") == [
            "📊 Brief du 30/12/2026 : 2 prioritaires, 1 à surveiller, "
            "1 filtré",
            "🔥 Accor (combo, mm50_touch) : touche la MM50",
            "🔥 Sanofi (combo, mm50_touch) : double top",
            "👀 À surveiller : Kering",
        ]

    def test_older_brief_is_marked_as_not_todays(self, make_digest):
        text = messages.brief(make_digest("2026-12-28"), TODAY)

        assert text.startswith(
            "⚠️ Pas de brief aujourd'hui (30/12/2026). "
            "Dernier brief, du 28/12/2026 :"
        )

    def test_brief_without_alert_and_missing_brief_are_explicit(
        self, make_digest
    ):
        assert "Aucune alerte détectée" in messages.brief(make_digest(), TODAY)
        assert "Aucun brief disponible" in messages.brief(None, TODAY)

    def test_watch_assets_are_dropped_before_the_high_ones(
        self, make_asset, make_digest
    ):
        high = [make_asset(f"High {i}", "high", i, "x" * 300) for i in (1, 2)]
        watch = [
            make_asset(f"Watched company {i:03}", "watch", 3 + i)
            for i in range(300)
        ]

        text = messages.brief(make_digest(assets=high + watch), TODAY)

        kept = text.count("Watched")
        assert messages.telegram_length(text) <= 4096
        assert text.count("🔥") == 2
        assert 0 < kept < 300
        assert "Watched company 000" in text
        assert f"non affichés : {300 - kept}" in text
        assert "300 à surveiller" in text

    def test_lowest_ranked_high_assets_are_dropped_next(
        self, make_asset, make_digest
    ):
        high = [
            make_asset(f"High {i}", "high", i, "x" * 1000) for i in range(1, 7)
        ]
        watch = [make_asset("Kering", "watch", 7)]

        text = messages.brief(
            make_digest(assets=high + watch, fallback_used=True), TODAY
        )

        assert messages.telegram_length(text) <= 4096
        assert "Kering" not in text
        assert "À surveiller : … non affichés : 1" in text
        assert "High 3" in text
        assert "High 4" not in text
        assert "non affichés : 3 prioritaires" in text
        assert "6 prioritaires" in text
        assert "Classement de secours" in text


class TestDay:
    def test_triggers_are_the_last_to_be_dropped(
        self, make_order, make_asset, make_digest
    ):
        orders = [
            make_order(_at(8, i), workflow_id=f"w{i}", workflow_name="n" * 100)
            for i in range(20)
        ]
        digest = make_digest(
            assets=[make_asset("Sanofi", "high", 1, "x" * 1500)]
        )

        text = messages.day(orders, digest, TODAY)

        assert messages.telegram_length(text) <= 4096
        assert text.count("•") == 20
        assert "non affichés : 1 prioritaire" in text

    def test_triggers_come_before_the_brief(self, make_order, make_digest):
        text = messages.day([make_order()], make_digest(), TODAY)

        assert text.index("DAX breakout") < text.index("Brief du")
