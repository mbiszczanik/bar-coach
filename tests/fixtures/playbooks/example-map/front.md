# Front -- Example Map

Invented playbook for the tests.

```yaml
map: Example Map v1.0
spots:
  - x: 1200
    z: 3400
reminders:
  - at: "5:00"
    text: Keep 400 metal banked
build:
  arm:
    - unit: armmex
      count: 2
      by: "0:40"
    - unit: armwin
      count: 3
      by: "1:30"
milestones:
  - id: t2_con_received
    stage: tech
  - id: t2_mex
    stage: tech
```
