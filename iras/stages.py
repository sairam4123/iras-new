# how each stage is announced, edit freely
# priority: lower plays first
# plays: times played on entering the stage
# gap: seconds between those plays
# repeat: seconds before announcing again while the stage lasts, None = never
STAGES = {
    "arrival": {"priority": 5, "plays": 2, "gap": 60, "repeat": None},
    "arrival_middle": {"priority": 5, "plays": 2, "gap": 60, "repeat": None},
    "arrival_shortly": {"priority": 4, "plays": 2, "gap": 30, "repeat": None},
    "arrival_shortly_middle": {"priority": 4, "plays": 2, "gap": 30, "repeat": None},
    "arrival_on": {"priority": 1, "plays": 3, "gap": 5, "repeat": None},
    "arrival_on_middle": {"priority": 1, "plays": 3, "gap": 10, "repeat": None},
    "on_platform": {"priority": 3, "plays": 2, "gap": 10, "repeat": 180},
    "departure": {"priority": 6, "plays": 2, "gap": 90, "repeat": 600},
    "departure_ready": {"priority": 2, "plays": 3, "gap": 0, "repeat": None},
    "no_info": {"priority": 7, "plays": 1, "gap": 0, "repeat": None},  # the easter egg
    "coach_pos": {"priority": 5, "plays": 1, "gap": 0, "repeat": 300},
}

# stages that also fetch and announce the coach positions
COACH_POS_STAGES = {"arrival", "departure"}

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
