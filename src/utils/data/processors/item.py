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
        self.data_file = Path_Config.items_data
        self.owned_file = Path_Config.scanned_counts
        self.output_file = Path_Config.items_processed

    def map_data(self, items: list[Item], name_map: dict) -> dict:
        """``{item id: count}``.

        Every item of the main dataset is listed (0 when not scanned). Items of
        the extra dataset are listed only when they were scanned.
        """
        extras = self.process_json(read_json_or(Path_Config.items_extra, []))
        # The scan file also holds equipment. Its names take part so that they
        # are neither mistaken for items nor reported as unknown.
        equipment = read_json_or(Path_Config.equipment_data, [])
        known = [item.name for item in items + extras]
        known += [row["name"] for row in equipment]
        pairs = assign_names(name_map, known)

        matched = set(pairs.values())
        unknown = [f"{n} x{c}" for n, c in name_map.items() if n not in matched]
        if unknown:
            logger.warning(f"Not in the item data, left out: {', '.join(unknown)}")

        # pop: a name shared by two ids must not be counted twice.
        result = {
            item.id: name_map.get(pairs.pop(item.name, None), 0) for item in items
        }
        for item in extras:
            if item.name in pairs:
                result[item.id] = name_map[pairs.pop(item.name)]
        return result
