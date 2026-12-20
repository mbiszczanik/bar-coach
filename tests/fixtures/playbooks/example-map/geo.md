# Geo -- Example Map

Invented playbook for the tests. It is not advice for any real map.

## General

Open with the first geothermal plant, then choose between two lines.

## Variant: self-tech

Build your own T2 lab and constructors.

## Variant: eco

Receive a T2 constructor from a teammate and spend the metal on economy.

```yaml
map: Example Map v1.0
spots:
  - x: 5000
    z: 1000
reminders:
  - at: "6:30"
    text: 4 T2 extractors, then the advanced geothermal
build:
  veh:
    arm:
      - unit: armgeo
        count: 1
        by: "2:00"
      - unit: armvp
        count: 1
        by: "3:00"
  bots:
    arm:
      - unit: armgeo
        count: 1
        by: "2:00"
      - unit: armlab
        count: 1
        by: "3:00"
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
```
