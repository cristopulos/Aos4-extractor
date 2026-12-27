# AoS4 Combat Roller — Unit Data Schema

This document defines the exact JSON schema used by the application to load unit and weapon profiles. All extracted unit data must conform to this schema.

## Storage

- **Primary file:** `resources/units.json`
- **Intermediate files:** `samples/units/<faction>.json`
- **Root wrapper:** `{ "units": [ ... ] }`

## Unit Object

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `id` | `string` | Yes | Unique lowercase snake_case identifier. Example: `clawlord_on_gnaw_beast` |
| `name` | `string` | Yes | Human-readable unit name. Example: `Clawlord on Gnaw-beast` |
| `faction` | `string` | Yes | Faction name. Example: `Skaven`, `Nighthaunt`. This value comes from the `name` field in `factions.toml` — not from the HTML filename. |
| `save` | `integer` | Yes | Save characteristic as a number (strip the `+`). Example: `4` for `4+` |
| `ward` | `integer \| null` | Yes | Ward save as a number, or `null` if the unit has no ward. Example: `5` for `5+`, `null` for `None` |
| `weapons` | `array<Weapon>` | Yes | List of weapon profiles. Can be empty `[]` but must be present. |

### Generating `id` from `name`

1. Convert to lowercase
2. Replace any sequence of non-alphanumeric characters with a single `_`
3. Trim leading/trailing underscores

Examples:
- `Clawlord on Gnaw-beast` → `clawlord_on_gnaw_beast`
- `Kelthannor, the Forest Prince` → `kelthannor_the_forest_prince`
- `Killaboss' Boss-stikka` → `killaboss_boss_stikka`
- `Brokk Grungsson, Lord-Magnate of Barak-Nar` → `brokk_grungsson_lord_magnate_of_barak_nar`

## Weapon Object

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `name` | `string` | Yes | Weapon name |
| `range` | `string \| null` | Yes | Range string (e.g. `"24\""`, `"2\""`) or `null` for melee |
| `attack` | `string` | Yes | Attacks as a dice expression or number. Examples: `"3"`, `"D6"`, `"D3+1"`, `"2D6"`, `"3D6"` |
| `to_hit` | `integer` | Yes | Hit target number (strip the `+`). Example: `3` for `3+` |
| `to_wound` | `integer` | Yes | Wound target number (strip the `+`). Example: `4` for `4+` |
| `rend` | `integer` | Yes | Rend value. **Must be negative or zero.** `-1`, `-2`, `0`. `0` means no rend. |
| `damage` | `string` | Yes | Damage as a dice expression or number. Examples: `"1"`, `"D3"`, `"D6"`, `"D3+3"` |
| `crit_hit` | `CritHit \| null` | Yes | Critical hit effect, or `null` if none/not mentioned |
| `companion` | `boolean` | No | `true` if the weapon has the Companion ability, so friendly bonuses skip it. Missing means `false` |
| `mortal_on_hit` | `boolean` | No | `true` if each hit inflicts the weapon's `damage` as mortal damage and the attack sequence ends. Missing means `false` |
| `ability` | `string \| null` | No | Extra bracketed weapon ability text (e.g. `Charge (+1 Damage)`, `Anti-INFANTRY (+1 Rend)`), shown in the UI only |

### `crit_hit` Object

| `type` | Additional fields | Description |
|--------|-------------------|-------------|
| `"auto_wound"` | None | Critical hit (6) auto-wounds |
| `"extra_hit"` | None | Critical hit (6) counts as 2 hits |
| `"mortal_wounds"` | None | Critical hit (6) deals the weapon's damage as mortal damage, skipping wound and save. A legacy `value` field is ignored. |

## Complete Example

```json
{
  "units": [
    {
      "id": "clawlord_on_gnaw_beast",
      "name": "Clawlord on Gnaw-beast",
      "faction": "Skaven",
      "save": 4,
      "ward": null,
      "weapons": [
        {
          "name": "Ratling Pistol",
          "range": null,
          "attack": "D6",
          "to_hit": 3,
          "to_wound": 3,
          "rend": -1,
          "damage": "1",
          "crit_hit": null,
          "companion": false
        },
        {
          "name": "Warpforged Halberd",
          "range": null,
          "attack": "5",
          "to_hit": 3,
          "to_wound": 4,
          "rend": -1,
          "damage": "2",
          "crit_hit": null,
          "companion": false
        },
        {
          "name": "Gnaw-beast's Chisel Fangs",
          "range": null,
          "attack": "4",
          "to_hit": 4,
          "to_wound": 3,
          "rend": -1,
          "damage": "D3",
          "crit_hit": null,
          "companion": false
        }
      ]
    },
    {
      "id": "skreech_verminking",
      "name": "Skreech Verminking",
      "faction": "Skaven",
      "save": 4,
      "ward": 5,
      "weapons": [
        {
          "name": "Glaive of the Rat King",
          "range": null,
          "attack": "7",
          "to_hit": 3,
          "to_wound": 2,
          "rend": -2,
          "damage": "3",
          "crit_hit": null,
          "companion": false
        }
      ]
    }
  ]
}
```

## Conversion Rules

When converting from Wahapedia markdown to this schema, apply these rules consistently:

1. **Save / Ward / Hit / Wound:** Always strip the trailing `+` and store as an integer.
2. **Ward "None":** Convert to JSON `null`.
3. **Rend dash (`-`):** Convert to `0`.
4. **Rend values:** Keep negative. `-1` stays `-1`, `-2` stays `-2`.
5. **Range:** If the markdown does not list a range for the weapon, use `null`.
6. **Attack / Damage dice:** Pass through exactly as written: `D6`, `D3`, `D3+3`, `2D6`, `3D6`.
7. **Crit effects:** If the source markdown does not mention crit effects, use `null`. Do not invent values.
8. **Abilities / points / keywords:** Do not include. Only names, save, ward, wounds (for reference), and weapon profiles.

## Intermediate File Naming

When producing intermediate JSON files, name them after the faction **slug** from `factions.toml`:
- `skaven.json`
- `nighthaunt.json`
- `kruleboyz.json`
- `kharadron-overlords.json`
- `slaves-to-darkness.json`
- `sylvaneth.json`

Place them in: `samples/units/`

## Validation Checklist

Before submitting a converted faction JSON:
- [ ] Every unit has `id`, `name`, `faction`, `save`, `ward`, `weapons`
- [ ] `id` is unique within the faction
- [ ] `id` uses only lowercase letters, numbers, and underscores
- [ ] `save` is an integer between 2 and 7
- [ ] `ward` is either an integer between 2 and 7, or `null`
- [ ] Every weapon has `name`, `range`, `attack`, `to_hit`, `to_wound`, `rend`, `damage`, `crit_hit`
- [ ] `rend` is 0 or a negative integer
- [ ] `attack` and `damage` are strings holding a number or a D3/D6 expression (`"1"`, `"2D6"`, `"D3+3"`)
- [ ] `range` is either a string or `null`
- [ ] The top-level object is `{ "units": [ ... ] }`
