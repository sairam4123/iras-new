# how each stage is announced, edit freely
# priority: lower plays first
# plays: times played on entering the stage
# gap: seconds between those plays
# repeat: seconds before announcing again while the stage lasts, None = never.
#   someone who walks in after the first plays hears it within this long
# age: seconds due but not played before it moves up a priority, None = never,
#   so a busy queue can't hold a low priority back for good
# fmt: off
STAGES = {
    "arrival": {"priority": 5, "plays": 2, "gap": 60, "repeat": 300, "age": 600},
    "arrival_middle": {"priority": 5, "plays": 2, "gap": 60, "repeat": 300, "age": 600},
    "arrival_shortly": {"priority": 4, "plays": 2, "gap": 30, "repeat": 180, "age": 600},
    "arrival_shortly_middle": {"priority": 4, "plays": 2, "gap": 30, "repeat": 180, "age": 600},
    "arrival_on": {"priority": 1, "plays": 3, "gap": 5, "repeat": 70, "age": None},
    "arrival_on_middle": {"priority": 1, "plays": 3, "gap": 10, "repeat": 70, "age": None},
    "on_platform": {"priority": 3, "plays": 2, "gap": 10, "repeat": 180, "age": None},
    "departure": {"priority": 6, "plays": 2, "gap": 90, "repeat": 7 * 60, "age": 600},
    "departure_ready": {"priority": 2, "plays": 3, "gap": 0, "repeat": 70, "age": 300},
    "no_info": {"priority": 7, "plays": 1, "gap": 0, "repeat": None, "age": 600},  # the easter egg
    "coach_pos": {"priority": 5, "plays": 1, "gap": 0, "repeat": 300, "age": 600},
}
# fmt: on

# stages that also fetch and announce the coach positions
COACH_POS_STAGES = {
    "arrival",
    "arrival_middle",
    "arrival_on",
    "arrival_on_middle",
    "departure",
}

# short stage names for the console status line and the dashboard
STAGE_LABELS = {
    "arrival": "ARRIVAL",
    "arrival_middle": "ARRIVAL",
    "arrival_shortly": "SHORTLY",
    "arrival_shortly_middle": "SHORTLY",
    "arrival_on": "ARRIVING",
    "arrival_on_middle": "ARRIVING",
    "on_platform": "ON PF",
    "departure": "DEPARTURE",
    "departure_ready": "READY",
    "no_info": "NO INFO",
    "coach_pos": "COACH POS",
}
