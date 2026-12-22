from django.core.management.base import BaseCommand

from market.intuition import ratings


class Command(BaseCommand):
    help = "Recalculate Intuition from existing settled trades and report a sample of the ranking."

    def handle(self, *args, **options):
        results = ratings()
        self.stdout.write(f"Players: {len(results)}; forecasts: {sum(count for _, count in results.values())}")
        ranked = sorted(results.values(), key=lambda item: (-item[0], -item[1]))
        for rank, (score, count) in enumerate(ranked[:10], 1):
            self.stdout.write(f"{rank:2}. score={round(score)} forecasts={count}")
