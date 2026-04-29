import streamlit as st
import pandas as pd
import matplotlib.pyplot as plt
from dataclasses import dataclass

# =========================
# VMC Multi-Agent Simulator
# MVP: CO2 + Humidity + VMC + Dehumidifier + Energy Cost
# =========================

@dataclass
class SimulationConfig:
    hours: int = 24
    timestep_minutes: int = 5
    room_volume_m3: float = 120.0
    outdoor_co2_ppm: float = 420.0
    outdoor_humidity_pct: float = 65.0
    initial_co2_ppm: float = 600.0
    initial_humidity_pct: float = 55.0
    co2_per_person_ppm_per_step: float = 18.0
    humidity_per_person_pct_per_step: float = 0.08
    shower_humidity_spike_pct: float = 12.0
    cooking_humidity_spike_pct: float = 7.0
    vmc_low_m3h: float = 60.0
    vmc_medium_m3h: float = 120.0
    vmc_high_m3h: float = 220.0
    vmc_power_low_w: float = 18.0
    vmc_power_medium_w: float = 45.0
    vmc_power_high_w: float = 95.0
    dehumidifier_power_w: float = 350.0
    dehumidifier_removal_pct_per_step: float = 0.9
    electricity_price_eur_kwh: float = 0.30
    co2_warning_ppm: float = 1000.0
    humidity_warning_pct: float = 60.0
    humidity_critical_pct: float = 68.0


class OccupantAgent:
    def occupants_at_step(self, step: int, steps_per_hour: int) -> int:
        hour = step / steps_per_hour
        # Simple daily profile
        if 0 <= hour < 7:
            return 2
        if 7 <= hour < 9:
            return 3
        if 9 <= hour < 18:
            return 0
        if 18 <= hour < 23:
            return 3
        return 2

    def activity_event(self, step: int, steps_per_hour: int) -> str:
        hour = step / steps_per_hour
        # Approximate events
        if 7.0 <= hour < 7.5:
            return "doccia"
        if 20.0 <= hour < 20.5:
            return "cucina"
        return "normale"


class SensorAgent:
    def read(self, co2: float, humidity: float) -> dict:
        # MVP: no sensor noise yet
        return {
            "co2_ppm": co2,
            "humidity_pct": humidity,
        }


class VMCControllerAgent:
    def decide(self, sensor_data: dict, config: SimulationConfig, strategy: str) -> str:
        co2 = sensor_data["co2_ppm"]
        humidity = sensor_data["humidity_pct"]

        if strategy == "Comfort aggressivo":
            if co2 > 850 or humidity > 58:
                return "alta"
            if co2 > 700 or humidity > 54:
                return "media"
            return "bassa"

        if strategy == "Risparmio energetico":
            if co2 > 1200 or humidity > 68:
                return "alta"
            if co2 > 950 or humidity > 62:
                return "media"
            return "bassa"

        # Bilanciata
        if co2 > 1000 or humidity > 65:
            return "alta"
        if co2 > 800 or humidity > 58:
            return "media"
        return "bassa"


class DehumidifierAgent:
    def decide(self, humidity: float, config: SimulationConfig, strategy: str) -> bool:
        if strategy == "Risparmio energetico":
            return humidity > config.humidity_critical_pct
        if strategy == "Comfort aggressivo":
            return humidity > 58
        return humidity > config.humidity_warning_pct


class EnergyAgent:
    def vmc_power(self, vmc_level: str, config: SimulationConfig) -> float:
        if vmc_level == "alta":
            return config.vmc_power_high_w
        if vmc_level == "media":
            return config.vmc_power_medium_w
        return config.vmc_power_low_w

    def step_cost(self, vmc_level: str, dehumidifier_on: bool, config: SimulationConfig) -> float:
        hours = config.timestep_minutes / 60
        power_w = self.vmc_power(vmc_level, config)
        if dehumidifier_on:
            power_w += config.dehumidifier_power_w
        return (power_w / 1000) * hours * config.electricity_price_eur_kwh


class EnvironmentAgent:
    def evolve(
        self,
        co2: float,
        humidity: float,
        occupants: int,
        activity: str,
        vmc_level: str,
        dehumidifier_on: bool,
        config: SimulationConfig,
    ) -> tuple[float, float]:
        # Internal production
        co2 += occupants * config.co2_per_person_ppm_per_step
        humidity += occupants * config.humidity_per_person_pct_per_step

        if activity == "doccia":
            humidity += config.shower_humidity_spike_pct
        elif activity == "cucina":
            humidity += config.cooking_humidity_spike_pct

        # Ventilation exchange effect
        airflow = {
            "bassa": config.vmc_low_m3h,
            "media": config.vmc_medium_m3h,
            "alta": config.vmc_high_m3h,
        }[vmc_level]

        air_change_fraction = min((airflow * (config.timestep_minutes / 60)) / config.room_volume_m3, 1.0)

        co2 = co2 * (1 - air_change_fraction) + config.outdoor_co2_ppm * air_change_fraction
        humidity = humidity * (1 - air_change_fraction) + config.outdoor_humidity_pct * air_change_fraction

        # Dehumidification
        if dehumidifier_on:
            humidity -= config.dehumidifier_removal_pct_per_step

        # Physical boundaries
        co2 = max(config.outdoor_co2_ppm, co2)
        humidity = min(max(humidity, 20), 95)

        return co2, humidity


def run_simulation(config: SimulationConfig, strategy: str) -> pd.DataFrame:
    steps_per_hour = int(60 / config.timestep_minutes)
    total_steps = config.hours * steps_per_hour

    occupant_agent = OccupantAgent()
    sensor_agent = SensorAgent()
    vmc_controller = VMCControllerAgent()
    dehumidifier_agent = DehumidifierAgent()
    energy_agent = EnergyAgent()
    environment_agent = EnvironmentAgent()

    co2 = config.initial_co2_ppm
    humidity = config.initial_humidity_pct
    cumulative_cost = 0.0

    rows = []

    for step in range(total_steps):
        hour = step / steps_per_hour
        occupants = occupant_agent.occupants_at_step(step, steps_per_hour)
        activity = occupant_agent.activity_event(step, steps_per_hour)

        sensor_data = sensor_agent.read(co2, humidity)
        vmc_level = vmc_controller.decide(sensor_data, config, strategy)
        dehumidifier_on = dehumidifier_agent.decide(humidity, config, strategy)

        step_cost = energy_agent.step_cost(vmc_level, dehumidifier_on, config)
        cumulative_cost += step_cost

        co2, humidity = environment_agent.evolve(
            co2=co2,
            humidity=humidity,
            occupants=occupants,
            activity=activity,
            vmc_level=vmc_level,
            dehumidifier_on=dehumidifier_on,
            config=config,
        )

        rows.append({
            "ora": hour,
            "occupanti": occupants,
            "attivita": activity,
            "co2_ppm": co2,
            "umidita_pct": humidity,
            "vmc": vmc_level,
            "deumidificatore": dehumidifier_on,
            "costo_step_eur": step_cost,
            "costo_cumulato_eur": cumulative_cost,
        })

    return pd.DataFrame(rows)


# =========================
# Streamlit UI
# =========================

st.set_page_config(page_title="VMC Multi-Agent Simulator", layout="wide")

st.title("VMC Multi-Agent Simulator")
st.caption("MVP: simulazione multi-agente per VMC, CO₂, umidità, deumidificazione e costo energetico")

with st.sidebar:
    st.header("Parametri")

    strategy = st.selectbox(
        "Strategia di controllo",
        ["Bilanciata", "Comfort aggressivo", "Risparmio energetico"]
    )

    hours = st.slider("Durata simulazione (ore)", 6, 72, 24)
    timestep_minutes = st.selectbox("Step temporale (minuti)", [1, 5, 10, 15], index=1)

    room_volume_m3 = st.number_input("Volume ambiente (m³)", min_value=30.0, max_value=1000.0, value=120.0, step=10.0)
    outdoor_humidity_pct = st.slider("Umidità esterna (%)", 20, 100, 65)
    electricity_price = st.number_input("Prezzo energia (€/kWh)", min_value=0.05, max_value=1.00, value=0.30, step=0.01)

    st.subheader("Soglie")
    co2_warning = st.slider("Soglia CO₂ comfort (ppm)", 700, 1500, 1000)
    humidity_warning = st.slider("Soglia umidità comfort (%)", 45, 75, 60)

config = SimulationConfig(
    hours=hours,
    timestep_minutes=timestep_minutes,
    room_volume_m3=room_volume_m3,
    outdoor_humidity_pct=outdoor_humidity_pct,
    electricity_price_eur_kwh=electricity_price,
    co2_warning_ppm=co2_warning,
    humidity_warning_pct=humidity_warning,
)

df = run_simulation(config, strategy)

col1, col2, col3, col4 = st.columns(4)

col1.metric("CO₂ media", f"{df['co2_ppm'].mean():.0f} ppm")
col2.metric("Umidità media", f"{df['umidita_pct'].mean():.1f}%")
col3.metric("Costo totale", f"€ {df['costo_cumulato_eur'].iloc[-1]:.2f}")
col4.metric("Ore deumidificatore ON", f"{df['deumidificatore'].sum() * config.timestep_minutes / 60:.1f} h")

st.divider()

st.subheader("Andamento CO₂")
fig1, ax1 = plt.subplots()
ax1.plot(df["ora"], df["co2_ppm"])
ax1.axhline(config.co2_warning_ppm, linestyle="--")
ax1.set_xlabel("Ora")
ax1.set_ylabel("CO₂ ppm")
st.pyplot(fig1)

st.subheader("Andamento umidità")
fig2, ax2 = plt.subplots()
ax2.plot(df["ora"], df["umidita_pct"])
ax2.axhline(config.humidity_warning_pct, linestyle="--")
ax2.set_xlabel("Ora")
ax2.set_ylabel("Umidità %")
st.pyplot(fig2)

st.subheader("Costo cumulato energia")
fig3, ax3 = plt.subplots()
ax3.plot(df["ora"], df["costo_cumulato_eur"])
ax3.set_xlabel("Ora")
ax3.set_ylabel("€")
st.pyplot(fig3)

st.subheader("Registro simulazione")
st.dataframe(df, use_container_width=True)

csv = df.to_csv(index=False).encode("utf-8")
st.download_button(
    label="Scarica risultati CSV",
    data=csv,
    file_name="vmc_multi_agent_results.csv",
    mime="text/csv",
)
