from src.core.paths import Path_Config
from src.utils.data.io import read_json_or
from src.utils.data.processors.base import BaseProcessor
from src.utils.data.shapes import Item
from src.utils.data.text_matcher import assign_names
from src.utils.log import get_logger

logger = get_logger("processors")

# Database names shared by several ids: the id that gets the scanned count.
# 200001 is the redeemable version of the shards, 200003 the ordinary one.
CANONICAL_IDS = {"Credit Card Shards": 200003}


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
        pairs = assign_names(scanned=name_map, known=known)

        matched = set(pairs.values())
        unknown = [f"{n} x{c}" for n, c in name_map.items() if n not in matched]
        if unknown:
            logger.warning(f"Not in the item data, left out: {', '.join(unknown)}")

        # One id per name, so a shared name is never counted twice.
        owners = {i.name: i.id for i in reversed(items + extras)} | CANONICAL_IDS
        counts = {
            item.id: name_map[pairs[item.name]]
            for item in items + extras
            if item.name in pairs and owners[item.name] == item.id
        }
        return {item.id: 0 for item in items} | counts
