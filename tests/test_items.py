import json

from src.utils.data.processors.item import ItemProcessor


def test_item_matching(path_config):
    items_data = [
        {
            "id": 120,
            "name": "Wolfsegg Iron Ore",
            "rarity": "N",
            "icon": "icon_120",
            "category": "Material",
            "sub_category": None,
            "tags": [],
        },
        {
            "id": 121,
            "name": "Wolfsegg Steel",
            "rarity": "N",
            "icon": "icon_121",
            "category": "Material",
            "sub_category": None,
            "tags": [],
        },
        {
            "id": 122,
            "name": "Low-Purity Wolfsegg Steel",
            "rarity": "R",
            "icon": "icon_122",
            "category": "Material",
            "sub_category": None,
            "tags": [],
        },
        {
            "id": 123,
            "name": "High-Purity Wolfsegg Steel",
            "rarity": "SR",
            "icon": "icon_123",
            "category": "Material",
            "sub_category": None,
            "tags": [],
        },
    ]
    owned_data = {"High Purity Wolfegg Steel": 2}

    # Write test files
    with open(path_config.items_data, "w") as f:
        json.dump(items_data, f)

    with open(path_config.scanned_counts, "w") as f:
        json.dump(owned_data, f)

    processor = ItemProcessor()
    processor.process()

    # Verify output
    with open(processor.output_file) as f:
        result = json.load(f)

    assert result["123"] == 2  # Should match via rapidfuzz


def _item(item_id, name, category="Material"):
    return {
        "id": item_id,
        "name": name,
        "rarity": "N",
        "icon": f"icon_{item_id}",
        "category": category,
        "sub_category": None,
        "tags": [],
    }


def _process(path_config, items, owned, extra=()):
    path_config.items_data.write_text(json.dumps(items))
    path_config.items_extra.write_text(json.dumps(list(extra)))
    path_config.scanned_counts.write_text(json.dumps(owned))
    processor = ItemProcessor()
    processor.process()
    return json.loads(processor.output_file.read_text())


def test_unowned_item_does_not_borrow_a_similar_items_count(path_config):
    items = [
        _item(4000, "Beginner Tech Notes (Hyakkiyako)"),
        _item(4003, "Superior Tech Notes (Hyakkiyako)"),
    ]
    result = _process(path_config, items, {"Beginner Tech Notes (Hyakkiyako)": 9})
    assert result == {"4000": 9, "4003": 0}


def test_extra_items_are_reported_only_when_scanned(path_config):
    extra = [
        _item(5000, "Wavecat Pillow", "Favor"),
        _item(10004, "Hina's Eleph", "SecretStone"),
        _item(10010, "Shiroko's Eleph", "SecretStone"),
    ]
    result = _process(
        path_config,
        [_item(7, "Total Assault Coin", "Coin")],
        {"Hina's Eleph": 60, "Wavecat Pillow": 1},
        extra,
    )
    assert result == {"7": 0, "5000": 1, "10004": 60}


def test_only_names_in_no_dataset_are_reported_unknown(path_config, monkeypatch):
    from src.utils.data.processors import item as item_module

    warnings = []
    monkeypatch.setattr(item_module.logger, "warning", warnings.append)
    path_config.equipment_data.write_text(json.dumps([{"name": "Sports Gloves"}]))
    _process(
        path_config,
        [_item(7, "Total Assault Coin", "Coin")],
        {"Total Assault Coin": 1, "Sports Gloves": 154, "Mystery Box": 2},
    )
    assert len(warnings) == 1
    assert "Mystery Box x2" in warnings[0]
    assert "Sports Gloves" not in warnings[0]


def test_credit_card_shards_count_goes_to_the_ordinary_id(path_config):
    items = [_item(200001, "Credit Card Shards"), _item(200003, "Credit Card Shards")]
    result = _process(path_config, items, {"Credit Card Shards": 12})
    assert result == {"200001": 0, "200003": 12}


def test_closest_spelling_wins_and_the_loser_stays_unmatched(path_config):
    items = [
        _item(122, "Low-Purity Wolfsegg Steel"),
        _item(123, "High-Purity Wolfsegg Steel"),
    ]
    # Both are closest to 123. The worse spelling comes first, and it is also
    # close enough to 122, but it must not fall back to it.
    owned = {"Hgh-Purty Wolfsegg Steel": 5, "High-Purity Wolfsegg Stel": 2}
    result = _process(path_config, items, owned)
    assert result == {"122": 0, "123": 2}
