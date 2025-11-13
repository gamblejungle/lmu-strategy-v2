
import math
from datetime import timedelta

import pandas as pd
import streamlit as st


# -----------------------------
# Core helpers
# -----------------------------

def seconds_to_hms(seconds: float) -> str:
    return str(timedelta(seconds=round(seconds)))


def simulate_strategy(cfg, tyre_every_n=1):
    """
    Simulate a race strategy for given configuration.

    Returns:
    - aggregates (race time, pit counts, etc.)
    - splash & dash flag
    - detailed pit-stop list (full strategy)
    """
    # Race time limit (without formation lap)
    total_time_s = cfg["race_duration_min"] * 60.0

    # Laps from time limit
    base_laps_time_limited = math.floor(total_time_s / cfg["avg_lap_time_s"])
    if base_laps_time_limited < 1:
        base_laps_time_limited = 1

    # Option: at most +1 lap beyond time
    race_laps = base_laps_time_limited + (1 if cfg["allow_extra_lap"] else 0)

    # Formation lap: fuel & tyre usage but not counted as race lap or race time
    formation_factor = 0.0
    if cfg["formation_lap_mode"] == "full":
        formation_factor = 1.0
    elif cfg["formation_lap_mode"] == "short":
        formation_factor = 0.5

    total_laps_race = race_laps

    # Resources at start
    tyre_stint_remaining = float(cfg["tyre_life_laps"])
    pit_time_total = 0.0

    # Fuel at start
    current_fuel_l = cfg["fuel_tank_l"] if cfg["start_with_full_tank"] else cfg["fuel_tank_l"] / 2.0

    # Apply formation lap usage
    if formation_factor > 0.0:
        current_fuel_l -= formation_factor * cfg["fuel_consumption_lap_l"]
        tyre_stint_remaining -= formation_factor

    if current_fuel_l < 0:
        current_fuel_l = 0.0

    fuel_laps_per_tank = math.floor(cfg["fuel_tank_l"] / cfg["fuel_consumption_lap_l"])
    fuel_laps_per_tank = max(fuel_laps_per_tank, 1)
    fuel_stint_laps = fuel_laps_per_tank

    current_fuel_laps = (
        math.floor(current_fuel_l / cfg["fuel_consumption_lap_l"])
        if cfg["fuel_consumption_lap_l"] > 0
        else total_laps_race
    )

    laps_done = 0
    tyres_since_change = 0

    fuel_stops = 0
    tyre_only_stops = 0
    brake_stops = 0
    driver_changes = 0

    last_refuel_fraction = 1.0
    last_refuel_index = None

    # Pit log
    pit_log = []
    pit_index = 0

    # Drivers: need num_drivers - 1 changes
    num_drivers = cfg.get("num_drivers", 1)
    min_driver_changes_needed = max(0, num_drivers - 1)
    driver_changes_done = 0

    # Brakes: optional single scheduled change
    include_brake_change = cfg.get("include_brake_change", False)
    brake_change_done = False

    def log_pit(lap_at_pit, fuel_added, tyres_changed, brakes_changed, driver_changed, is_splash_candidate):
        nonlocal pit_index
        pit_index += 1
        pit_log.append(
            {
                "pit_index": pit_index,
                "lap_at_pit": lap_at_pit,
                "fuel_added_l": round(fuel_added, 2),
                "tyres_changed": tyres_changed,
                "brakes_changed": brakes_changed,
                "driver_changed": driver_changed,
                "is_splash_candidate": is_splash_candidate,
            }
        )

    # Main race loop
    while laps_done < total_laps_race:
        laps_left = total_laps_race - laps_done

        # How many laps can we still do on current resources
        if current_fuel_laps > 0:
            planned_laps = min(current_fuel_laps, laps_left)
        else:
            planned_laps = min(fuel_stint_laps, laps_left)

        planned_laps = min(planned_laps, tyre_stint_remaining)

        if planned_laps <= 0:
            # Immediate pit needed (fuel or tyres)
            need_fuel = current_fuel_laps <= 0
            need_tyres = tyre_stint_remaining <= 0

            if need_fuel:
                fuel_stops += 1

                laps_after = min(fuel_stint_laps, laps_left)
                fuel_needed_l = max(laps_after * cfg["fuel_consumption_lap_l"] - current_fuel_l, 0.0)
                fuel_needed_l = min(fuel_needed_l, cfg["fuel_tank_l"] - current_fuel_l)
                refuel_time = fuel_needed_l / cfg["refuel_rate_lps"] if cfg["refuel_rate_lps"] > 0 else 0.0
                last_refuel_fraction = fuel_needed_l / cfg["fuel_tank_l"] if cfg["fuel_tank_l"] > 0 else 1.0
                last_refuel_index = pit_index + 1

                # Tyre policy
                change_tyres = (tyres_since_change >= (tyre_every_n - 1)) or need_tyres
                tyre_time = cfg["tyre_change_time_s"] if change_tyres else 0.0
                if change_tyres:
                    tyres_since_change = 0
                    tyre_stint_remaining = float(cfg["tyre_life_laps"])
                else:
                    tyres_since_change += 1

                # Brake change: optional, at first opportunity near mid-race if enabled
                change_brakes = False
                brake_time = 0.0
                if include_brake_change and not brake_change_done:
                    # If we are in second half of race or this is last planned fuel stop, do brake change here
                    if laps_done >= total_laps_race / 2 or laps_left <= fuel_stint_laps:
                        change_brakes = True
                        brake_time = cfg["brake_change_time_s"]
                        brake_change_done = True
                        brake_stops += 1

                # Driver change only on fuel stops, until required count is met
                driver_changed = False
                if driver_changes_done < min_driver_changes_needed and num_drivers > 1:
                    driver_changed = True
                    driver_changes_done += 1
                    driver_changes += 1
                    driver_time = cfg["driver_change_time_s"]
                else:
                    driver_time = 0.0

                pit_time_total += cfg["pitlane_loss_s"] + refuel_time + tyre_time + brake_time + driver_time

                log_pit(
                    lap_at_pit=laps_done,
                    fuel_added=fuel_needed_l,
                    tyres_changed=change_tyres,
                    brakes_changed=change_brakes,
                    driver_changed=driver_changed,
                    is_splash_candidate=False,
                )

                current_fuel_l += fuel_needed_l
                current_fuel_laps = (
                    math.floor(current_fuel_l / cfg["fuel_consumption_lap_l"])
                    if cfg["fuel_consumption_lap_l"] > 0
                    else total_laps_race
                )
                continue

            elif need_tyres:
                tyre_only_stops += 1
                pit_time_total += cfg["pitlane_loss_s"] + cfg["tyre_change_time_s"]
                tyre_stint_remaining = float(cfg["tyre_life_laps"])
                tyres_since_change = 0

                log_pit(
                    lap_at_pit=laps_done,
                    fuel_added=0.0,
                    tyres_changed=True,
                    brakes_changed=False,
                    driver_changed=False,
                    is_splash_candidate=False,
                )
                continue
            else:
                planned_laps = 1

        # Drive stint
        laps_done += planned_laps
        current_fuel_l -= planned_laps * cfg["fuel_consumption_lap_l"]
        current_fuel_laps = (
            math.floor(current_fuel_l / cfg["fuel_consumption_lap_l"])
            if cfg["fuel_consumption_lap_l"] > 0
            else total_laps_race
        )
        tyre_stint_remaining -= planned_laps

        # End of stint -> fuel stop if laps remain
        if laps_done < total_laps_race:
            fuel_stops += 1
            laps_left = total_laps_race - laps_done
            next_stint_laps = min(fuel_stint_laps, laps_left, tyre_stint_remaining)
            if next_stint_laps <= 0:
                next_stint_laps = min(fuel_stint_laps, laps_left)

            target_fuel_l = next_stint_laps * cfg["fuel_consumption_lap_l"]
            fuel_needed_l = max(target_fuel_l - current_fuel_l, 0.0)
            fuel_needed_l = min(fuel_needed_l, cfg["fuel_tank_l"] - current_fuel_l)
            refuel_time = fuel_needed_l / cfg["refuel_rate_lps"] if cfg["refuel_rate_lps"] > 0 else 0.0
            last_refuel_fraction = fuel_needed_l / cfg["fuel_tank_l"] if cfg["fuel_tank_l"] > 0 else 1.0
            last_refuel_index = pit_index + 1

            # Tyres
            change_tyres = (tyres_since_change >= (tyre_every_n - 1)) or (tyre_stint_remaining <= 0)
            tyre_time = cfg["tyre_change_time_s"] if change_tyres else 0.0
            if change_tyres:
                tyres_since_change = 0
                tyre_stint_remaining = float(cfg["tyre_life_laps"])
            else:
                tyres_since_change += 1

            # Brakes (optional single change)
            change_brakes = False
            brake_time = 0.0
            if include_brake_change and not brake_change_done:
                if laps_done >= total_laps_race / 2 or laps_left <= fuel_stint_laps:
                    change_brakes = True
                    brake_time = cfg["brake_change_time_s"]
                    brake_change_done = True
                    brake_stops += 1

            # Driver change
            driver_changed = False
            if driver_changes_done < min_driver_changes_needed and num_drivers > 1:
                driver_changed = True
                driver_changes_done += 1
                driver_changes += 1
                driver_time = cfg["driver_change_time_s"]
            else:
                driver_time = 0.0

            pit_time_total += cfg["pitlane_loss_s"] + refuel_time + tyre_time + brake_time + driver_time

            log_pit(
                lap_at_pit=laps_done,
                fuel_added=fuel_needed_l,
                tyres_changed=change_tyres,
                brakes_changed=change_brakes,
                driver_changed=driver_changed,
                is_splash_candidate=False,
            )

            current_fuel_l += fuel_needed_l
            current_fuel_laps = (
                math.floor(current_fuel_l / cfg["fuel_consumption_lap_l"])
                if cfg["fuel_consumption_lap_l"] > 0
                else total_laps_race
            )

    green_time = total_laps_race * cfg["avg_lap_time_s"]
    race_time_est = green_time + pit_time_total

    # Splash & dash: last refuel < 50% tank & at least 2 fuel stops
    splash_like = False
    if fuel_stops >= 2 and last_refuel_fraction < 0.5 and last_refuel_index is not None:
        splash_like = True
        for stop in pit_log:
            if stop["pit_index"] == last_refuel_index:
                stop["is_splash_candidate"] = True

    return {
        "tyre_every_n": tyre_every_n,
        "total_laps_race": total_laps_race,
        "fuel_stops": fuel_stops,
        "tyre_only_stops": tyre_only_stops,
        "brake_stops": brake_stops,
        "driver_changes": driver_changes,
        "pit_time_total_s": pit_time_total,
        "green_time_s": green_time,
        "race_time_est_s": race_time_est,
        "race_time_est_hms": seconds_to_hms(race_time_est),
        "splash_and_dash": splash_like,
        "pit_log": pit_log,
    }


# -----------------------------
# Streamlit UI
# -----------------------------

st.set_page_config(page_title="LMU Strategy Builder – Send It Anyway", layout="wide")

st.title("Le Mans Ultimate – Strategy Builder")
st.caption("Calculate race strategies (fuel, tyres, optional brake change, drivers) including splash & dash variants.")


col_race, col_car, col_pit = st.columns(3)

with col_race:
    st.subheader("Race")
    race_duration_min = st.number_input("Race duration (minutes)", 10, 24*60, 120, 5)
    avg_lap_time_s_base = st.number_input("Average lap time – dry (s)", 40.0, 600.0, 100.0, 0.1)

    weather = st.selectbox("Conditions", ["Dry", "Wet"])
    wet_laptime_plus_pct = st.slider("Wet: slower by (%)", 0, 50, 8)
    wet_fuel_mult = st.slider("Wet: fuel consumption multiplier (%)", 80, 130, 100) / 100.0
    wet_tyre_life_pct = st.slider("Wet: tyre life (% vs dry)", 30, 150, 90)

    allow_extra_lap = st.checkbox("Race can extend by max 1 extra lap", True)

    formation_mode = st.selectbox(
        "Formation lap",
        [
            ("short", "Short formation lap"),
            ("full", "Full formation lap"),
        ],
        format_func=lambda x: x[1],
    )
    formation_lap_mode = formation_mode[0]

with col_car:
    st.subheader("Fuel / tyres / brakes")
    fuel_tank_l = st.number_input("Fuel tank capacity (L)", 10.0, 200.0, 90.0, 0.5)
    fuel_consumption_lap_l_base = st.number_input("Fuel consumption per lap – dry (L/lap)", 0.5, 20.0, 3.2, 0.1)
    refuel_rate_lps = st.number_input("Refuelling rate (L/s)", 0.5, 10.0, 2.5, 0.1)

    tyre_life_laps_base = st.number_input("Tyre life – dry (laps)", 1, 200, 40, 1)
    tyre_change_time_s = st.number_input("Tyre change time (s)", 1.0, 120.0, 22.0, 0.5)

    include_brake_change = st.checkbox("Include one scheduled brake change", False)
    brake_change_time_s = st.number_input("Brake change time (s)", 10.0, 300.0, 60.0, 1.0)

with col_pit:
    st.subheader("Pit lane / drivers")
    pitlane_loss_s = st.number_input("Pit lane time loss (entry+exit+base) (s)", 1.0, 60.0, 18.0, 0.5)
    driver_change_time_s = st.number_input("Driver change time (s)", 0.0, 60.0, 8.0, 0.5)
    num_drivers = st.slider("Number of drivers", 1, 6, 2)
    start_with_full_tank = st.checkbox("Start with full tank", True)

    stint_margin_s = st.number_input("Safety margin per stint (s)", 0.0, 60.0, 0.0, 0.5)

st.markdown("---")

# Apply weather modifiers
avg_lap_time_s = avg_lap_time_s_base
fuel_consumption_lap_l = fuel_consumption_lap_l_base
tyre_life_laps = tyre_life_laps_base

if weather == "Wet":
    avg_lap_time_s *= (1.0 + wet_laptime_plus_pct / 100.0)
    fuel_consumption_lap_l *= wet_fuel_mult
    tyre_life_laps = max(1, int(tyre_life_laps_base * (wet_tyre_life_pct / 100.0)))

cfg = {
    "race_duration_min": race_duration_min,
    "avg_lap_time_s": avg_lap_time_s,
    "fuel_tank_l": fuel_tank_l,
    "fuel_consumption_lap_l": fuel_consumption_lap_l,
    "refuel_rate_lps": refuel_rate_lps,
    "tyre_life_laps": tyre_life_laps,
    "tyre_change_time_s": tyre_change_time_s,
    "pitlane_loss_s": pitlane_loss_s,
    "driver_change_time_s": driver_change_time_s,
    "start_with_full_tank": start_with_full_tank,
    "stint_time_margin_s": stint_margin_s,
    "allow_extra_lap": allow_extra_lap,
    "formation_lap_mode": formation_lap_mode,
    "num_drivers": num_drivers,
    "include_brake_change": include_brake_change,
    "brake_change_time_s": brake_change_time_s,
}

st.subheader("Effective parameters")
formation_desc = {
    "short": "short formation lap",
    "full": "full formation lap",
}[formation_lap_mode]

st.write(
    f"Conditions: **{weather}**  |  Avg lap: **{avg_lap_time_s:.2f} s**  |  "
    f"Fuel consumption: **{fuel_consumption_lap_l:.3f} L/lap**  |  "
    f"Tyre life: **{tyre_life_laps} laps**  |  "
    f"Formation lap: **{formation_desc}**  |  "
    f"Drivers: **{num_drivers}**"
)

st.markdown("---")

tyre_every_n_options = [1, 2, 3]
rows = []
for n in tyre_every_n_options:
    res = simulate_strategy(cfg, tyre_every_n=n)
    res["tyre_policy"] = f"Tyre change every {n} fuel stop(s)"
    res["strategy_type"] = "Splash & dash" if res["splash_and_dash"] else "Standard"
    rows.append(res)

df = pd.DataFrame(rows).sort_values("race_time_est_s")

if df.empty:
    st.error("No results – check input parameters.")
    st.stop()

# At least two strategies: best overall + best splash & dash (if exists)
best_overall = df.iloc[0]
splash_candidates = df[df["splash_and_dash"]]
best_splash = None
if not splash_candidates.empty:
    best_splash = splash_candidates.iloc[0]

st.subheader("Recommended strategies")

cols = st.columns(2)

def render_strategy_block(title, row):
    st.markdown(f"### {title}")
    st.write(f"**Type:** {row['strategy_type']}")
    st.write(f"Estimated race time: **{row['race_time_est_hms']}**")
    st.write(
        f"Fuel stops: **{row['fuel_stops']}**, "
        f"tyre-only: **{row['tyre_only_stops']}**, "
        f"brake stops (scheduled): **{row['brake_stops']}**, "
        f"driver changes: **{row['driver_changes']}**"
    )
    st.write(f"Tyre policy: {row['tyre_policy']}")

    pit_log = row["pit_log"]
    if pit_log:
        st.markdown("#### Pit stop details")
        pit_df = pd.DataFrame(pit_log)
        pit_df = pit_df.rename(
            columns={
                "pit_index": "Pit #",
                "lap_at_pit": "Lap at pit-in",
                "fuel_added_l": "Fuel added (L)",
                "tyres_changed": "Tyres changed",
                "brakes_changed": "Brake change",
                "driver_changed": "Driver change",
                "is_splash_candidate": "Splash & dash stop",
            }
        )
        st.dataframe(pit_df)

with cols[0]:
    render_strategy_block("🥇 Fastest overall", best_overall)

with cols[1]:
    if best_splash is not None and best_splash.name != best_overall.name:
        render_strategy_block("⚡ Best Splash & Dash", best_splash)
    else:
        if len(df) > 1:
            second = df.iloc[1]
            render_strategy_block("⚡ Second-best strategy", second)
        else:
            st.write("No second strategy to show.")

st.markdown("---")
st.subheader("All strategy variants")

display_df = df[[
    "strategy_type",
    "tyre_policy",
    "total_laps_race",
    "fuel_stops",
    "tyre_only_stops",
    "brake_stops",
    "driver_changes",
    "pit_time_total_s",
    "race_time_est_hms",
]].reset_index(drop=True)

display_df = display_df.rename(
    columns={
        "strategy_type": "Strategy type",
        "tyre_policy": "Tyre policy",
        "total_laps_race": "Race laps (driven)",
        "fuel_stops": "Fuel stops",
        "tyre_only_stops": "Tyre-only stops",
        "brake_stops": "Brake stops (scheduled)",
        "driver_changes": "Driver changes",
        "pit_time_total_s": "Total pit time (s)",
        "race_time_est_hms": "Estimated race time",
    }
)

st.dataframe(display_df)

csv = df.to_csv(index=False).encode("utf-8")
st.download_button(
    label="📥 Download results as CSV",
    data=csv,
    file_name="lmu_strategy_results.csv",
    mime="text/csv",
)
