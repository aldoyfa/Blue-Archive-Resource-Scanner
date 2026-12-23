from src.core.paths import Path_Config
from src.utils.data.io import read_json_or
from src.utils.data.processors.base import BaseProcessor
from src.utils.data.shapes import Item
from src.utils.data.text_matcher import assign_names
from src.utils.log import get_logger

logger = get_logger("processors")


class ItemProcessor(BaseProcessor):
    def __init__(self):
        self.dataclass = Item
        self.processed_file = Path_Config.items_processed
        self.owned_file = Path_Config.scanned_counts
        self.output_file = Path_Config.final_items

    def map_data(self, items: list[Item], name_map: dict) -> dict:
        """``{item id: count}``.

        Every item of the main dataset is listed (0 when not scanned). Items of
        the extra dataset are listed only when they were scanned.
        """
        extras = self.process_json(read_json_or(Path_Config.items_extra, []))
        pairs = assign_names(name_map, [item.name for item in items + extras])

        result = {}
        for item in items:
            # pop: a name shared by two IDs must not be counted twice
            scanned = pairs.pop(item.name, None)
            result[item.id] = name_map[scanned] if scanned is not None else 0
        for item in extras:
            scanned = pairs.pop(item.name, None)
            if scanned is not None:
                result[item.id] = name_map[scanned]

        self._report_unknown(name_map, items + extras)
        return result

    @staticmethod
    def _report_unknown(name_map: dict, items: list[Item]) -> None:
        """Log scanned names no dataset knows, so they do not vanish silently."""
        equipment = read_json_or(Path_Config.equipment_processed, [])
        known = [item.name for item in items] + [row["name"] for row in equipment]
        matched = set(assign_names(name_map, known).values())
        unknown = [f"{n} x{c}" for n, c in name_map.items() if n not in matched]
        if unknown:
            logger.warning(f"Not in the item data, left out: {', '.join(unknown)}")
