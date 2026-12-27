# Geo -- Example Map

Invented playbook for the tests. It is not advice for any real map.

## General

Open with the first geothermal plant, then choose between two lines.

## Variant: self-tech

Build your own T2 lab and constructors.

## Variant: eco

Receive a T2 constructor from a teammate and spend the metal on economy.

```yaml
map: Example Map
spots:
  - x: 1200
    z: 3400
  - x: 6800
    z: 4100
reminders:
  - at: "5:00"
    text: Keep 400 metal banked
  - at: "9:00"
    text: T2 constructor arrives, start a T2 extractor
build:
  veh:
    arm:
      - unit: armmex
        count: 2
        by: "0:40"
      - unit: armwin
        count: 3
        by: "1:30"
  bots:
    arm:
      - unit: armmex
        count: 2
        by: "0:45"
    cor:
      - unit: cormex
        count: 2
        by: "0:45"
milestones:
  - id: t1_geo
    stage: open
  - id: metal_donated
    stage: open
    target_s: 240
    variant: eco
  - id: t2_con_received
    stage: tech
    variant: eco
  - id: t2_lab
    stage: tech
  - id: vent_advanced
    stage: plays
    optional: true
  - id: vent_safe
    stage: plays
    optional: true
  - id: air_plant
    stage: plays
    optional: true
  - id: bomber_pack
    stage: plays
    optional: true
  - id: stealth_raid
    stage: plays
    optional: true
  - id: t2_artillery
    stage: plays
    optional: true
  - id: static_defense
    stage: plays
    optional: true
variants:
  - name: self-tech
    when: t2_lab
    unless: t2_con_received
  - name: eco
levers:
  - constraint: build_power
    do: Add Construction Turrets on assist of the T2 lab
  - constraint: metal_income
    do: Build two more metal extractors before the T2 lab
```
