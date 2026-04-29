import streamlit as st
import pandas as pd
import matplotlib.pyplot as plt
from dataclasses import dataclass

# =========================================================
# VMC Multi-Agent Simulator
# MVP: CO2 + Umidità + VMC + Deumidificatore + Energia
# Con: finestra decisa dagli occupanti + controllo manuale occupanti
# =========================================================


@dataclass
class SimulationConfig:
    hours: int = 24
    timestep_minutes: int = 5

    room_volume_m3: float = 120.0

    outdoor_co2_ppm: float = 420.0
    outdoor_humidity_pct: float = 65.0
    outdoor_temp_c: float = 10.0
    indoor_temp_c: float = 22.0

    initial_co2_ppm: float = 600.0
    initial_humidity_pct: float = 55.0

    co2_per_person_ppm_per_step: float = 60.0
    humidity_per_person_pct_per_step: float = 0.3

    shower_humidity_total_pct: float = 12.0
    cooking_humidity_total_pct: float = 7.0
    shower_duration_minutes: int = 30
    cooking_duration_minutes: int = 30

    vmc_low_m3h: float = 5.0
    vmc_medium_m3h: float = 120.0
    vmc_high_m3h: float = 220.0

    vmc_power_low_w: float = 18.0
    vmc_power_medium_w: float = 45.0
    vmc_power_high_w: float = 95.0

    dehumidifier_power_w: float = 350.0
    dehumidifier_removal_pct_per_step: float = 0.9

    window_extra_airflow_m3h: float = 450.0

    electricity_price_eur_kwh: float = 0.30

    filter_efficiency: float = 1.0

    co2_warning_ppm: float = 1000.0
    humidity_warning_pct: float = 60.0
    humidity_critical_pct: float = 68.0

    # Massa igroscopica edificio: 0 = nessun assorbimento, valori più alti = più inerzia
    moisture_mass_strength: float = 0.08
    initial_wall_moisture_pct: float = 55.0


class OccupantAgent:
    def occupants_at_step(self, step: int, steps_per_hour: int) -> int:
        hour = step / steps_per_hour

        # Profilo giornaliero semplice
        if 0 <= hour < 7:
            return 2
        if 7 <= hour < 9:
            return 3
        if 9 <= hour < 18:
            return 0
        if 18 <= hour < 23:
            return 3
        return 2

    def activity_event(self, step: int, steps_per_hour: int, config: SimulationConfig) -> str:
        hour = step / steps_per_hour

        shower_start = 7.0
        shower_end = shower_start + config.shower_duration_minutes / 60

        cooking_start = 20.0
        cooking_end = cooking_start + config.cooking_duration_minutes / 60

        if shower_start <= hour < shower_end:
            return "doccia"
        if cooking_start <= hour < cooking_end:
            return "cucina"
        return "normale"

    def activity_humidity_gain(self, activity: str, config: SimulationConfig) -> float:
        if activity == "doccia":
            steps = max(config.shower_duration_minutes / config.timestep_minutes, 1)
            return config.shower_humidity_total_pct / steps

        if activity == "cucina":
            steps = max(config.cooking_duration_minutes / config.timestep_minutes, 1)
            return config.cooking_humidity_total_pct / steps

        return 0.0

    def decide_window_opening(
        self,
        step: int,
        steps_per_hour: int,
        occupants: int,
        co2: float,
        humidity: float,
        indoor_temp: float,
        outdoor_temp: float,
        outdoor_humidity: float,
        enabled: bool,
        behavior: str,
    ) -> bool:
        if not enabled or occupants == 0:
            return False

        hour = step / steps_per_hour
        temp_diff = indoor_temp - outdoor_temp

        # Le persone aprono soprattutto mattina e sera
        in_realistic_window_time = (7 <= hour <= 10) or (18 <= hour <= 22)
        if not in_realistic_window_time:
            return False

        feels_stuffy = co2 > 950
        feels_hot = temp_diff > 3
        feels_humid = humidity > 62

        outside_too_humid = outdoor_humidity > 75
        outside_too_hot = outdoor_temp > indoor_temp

        if behavior == "Prudente":
            # Apre solo se conviene davvero
            return (feels_stuffy or feels_hot or feels_humid) and not outside_too_humid and not outside_too_hot

        if behavior == "Impulsivo":
            # Apre se sente disagio, anche quando fuori non conviene
            return feels_stuffy or feels_hot or feels_humid

        # Normale: evita casi sfavorevoli, ma non è perfetto
        if outside_too_humid and not feels_stuffy:
            return False
        if outside_too_hot and not feels_stuffy:
            return False

        return feels_stuffy or feels_hot or feels_humid


class WindowAgent:
    def is_open(self, occupant_decision: bool) -> bool:
        return occupant_decision


class SensorAgent:
    def read(self, co2: float, humidity: float) -> dict:
        # MVP: sensori ideali, senza errore
        return {
            "co2_ppm": co2,
            "humidity_pct": humidity,
        }


class VMCControllerAgent:
    def decide(self, sensor_data: dict, config: SimulationConfig, strategy: str, hour: float) -> str:
        co2 = sensor_data["co2_ppm"]
        humidity = sensor_data["humidity_pct"]
        outdoor_humidity = config.outdoor_humidity_pct

        is_night = hour < 6 or hour > 22
        outside_bad = outdoor_humidity > humidity

        # PRIORITÀ 1: sicurezza aria
        # PRIORITÀ CO₂ (più aggressiva)
        if co2 > 900:
            return "alta"
        if co2 > 800:
            return "media"

        # STRATEGIA INTELLIGENTE
        if strategy == "Intelligente":

            # NOTTE → meno ventilazione, più deumidificazione
            if is_night:
                if co2 > 900:
                    return "media"
                return "bassa"

            # ESTERNO UMIDO → evita ventilazione inutile
            if outside_bad:
                if co2 > 850:
                    return "media"
                if humidity > 65:
                    return "bassa"
                return "media"

            # GIORNO NORMALE
            if co2 > 900 or humidity > 62:
                return "media"

            return "bassa"

        # fallback vecchie strategie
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

        # bilanciata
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


class FilterAgent:
    def airflow_multiplier(self, filter_status: str) -> float:
        if filter_status == "Pulito":
            return 1.0
        if filter_status == "Medio":
            return 0.8
        if filter_status == "Sporco":
            return 0.6
        return 1.0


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
    window_open: bool,
    config: SimulationConfig,
    wall_moisture: float,
) -> tuple[float, float, float]:
        # Produzione interna da persone
        co2 += occupants * config.co2_per_person_ppm_per_step
        humidity += occupants * config.humidity_per_person_pct_per_step

        # Eventi domestici
        # Eventi domestici distribuiti nel tempo
        # Non aggiungiamo più un picco istantaneo: il guadagno arriva gradualmente.
        if activity == "doccia":
            steps = max(config.shower_duration_minutes / config.timestep_minutes, 1)
            humidity += config.shower_humidity_total_pct / steps
        elif activity == "cucina":
            steps = max(config.cooking_duration_minutes / config.timestep_minutes, 1)
            humidity += config.cooking_humidity_total_pct / steps

        # Portata VMC teorica
        vmc_airflow = {
            "bassa": config.vmc_low_m3h,
            "media": config.vmc_medium_m3h,
            "alta": config.vmc_high_m3h,
        }[vmc_level]

        # Il filtro sporco riduce solo la portata VMC, non quella della finestra
        airflow = vmc_airflow * config.filter_efficiency

        # Effetto finestra aperta
        if window_open:
            airflow += config.window_extra_airflow_m3h

        # Frazione d'aria ricambiata nello step
        air_change_fraction = min(
            (airflow * (config.timestep_minutes / 60)) / config.room_volume_m3,
            1.0,
        )

        # CO2 e umidità tendono verso i valori esterni
        co2 = co2 * (1 - air_change_fraction) + config.outdoor_co2_ppm * air_change_fraction
        humidity = humidity * (1 - air_change_fraction) + config.outdoor_humidity_pct * air_change_fraction

        # Deumidificazione
        if dehumidifier_on:
            humidity -= config.dehumidifier_removal_pct_per_step

        # Massa igroscopica edificio
        # Se l'aria è più umida dei materiali, i materiali assorbono umidità.
        # Se l'aria è più secca dei materiali, i materiali rilasciano umidità.
        moisture_exchange = (humidity - wall_moisture) * config.moisture_mass_strength
        humidity -= moisture_exchange
        wall_moisture += moisture_exchange * 0.25

        # Limiti fisici semplificati
        co2 = max(config.outdoor_co2_ppm, co2)
        humidity = min(max(humidity, 20), 95)

        return co2, humidity, wall_moisture

# =========================
# MPC CONTROLLER (NUOVO)
# =========================

MPC_ACTIONS = [
    {"vmc": "bassa", "dehum": False},
    {"vmc": "media", "dehum": False},
    {"vmc": "alta", "dehum": False},
    {"vmc": "bassa", "dehum": True},
]

def compute_cost_mpc(co2, humidity, vmc_level, dehum, config):
    
    co2_pen = (co2 - 600) / 200
    hum_pen = (humidity - 50) / 15
    co2_pen = max(0, co2_pen)
    hum_pen = max(0, hum_pen)
    

    vmc_power = {
        "bassa": config.vmc_power_low_w,
        "media": config.vmc_power_medium_w,
        "alta": config.vmc_power_high_w,
    }[vmc_level]

    energy = vmc_power
    if dehum:
        energy += config.dehumidifier_power_w
    
    return (
    5.0 * co2_pen**2 +
    3.0 * hum_pen**2 +
    0.0005 * energy
    )

    
def choose_action_mpc(
    co2,
    humidity,
    occupants,
    activity,
    window_open,
    wall_moisture,
    config,
    environment_agent,
):

    H = 4  # orizzonte breve (più veloce)

    best_cost = float("inf")
    best_action = MPC_ACTIONS[0]

    for action in MPC_ACTIONS:

        sim_co2 = co2
        sim_hum = humidity
        sim_wall = wall_moisture

        total_cost = 0

        for _ in range(H):

            sim_co2, sim_hum, sim_wall = environment_agent.evolve(
                co2=sim_co2,
                humidity=sim_hum,
                occupants=occupants,
                activity=activity,
                vmc_level=action["vmc"],
                dehumidifier_on=action["dehum"],
                window_open=window_open,
                config=config,
                wall_moisture=sim_wall,
            )

            total_cost += compute_cost_mpc(
                sim_co2,
                sim_hum,
                action["vmc"],
                action["dehum"],
                config,
            )

        if total_cost < best_cost:
            best_cost = total_cost
            best_action = action

    return best_action


def run_simulation(
    config: SimulationConfig,
    strategy: str,
    window_enabled: bool,
    occupant_behavior: str,
    manual_occupants_enabled: bool,
    manual_occupants: int,
    filter_status: str,
) -> pd.DataFrame:

    steps_per_hour = int(60 / config.timestep_minutes)
    total_steps = config.hours * steps_per_hour

    occupant_agent = OccupantAgent()
    window_agent = WindowAgent()
    sensor_agent = SensorAgent()
    filter_agent = FilterAgent()
    energy_agent = EnergyAgent()
    environment_agent = EnvironmentAgent()

    co2 = config.initial_co2_ppm
    humidity = config.initial_humidity_pct
    wall_moisture = config.initial_wall_moisture_pct
    cumulative_cost = 0.0

    rows = []

    for step in range(total_steps):

        hour = step / steps_per_hour
        config.filter_efficiency = filter_agent.airflow_multiplier(filter_status)

        occupants = occupant_agent.occupants_at_step(step, steps_per_hour)
        if manual_occupants_enabled:
            occupants = manual_occupants

        activity = occupant_agent.activity_event(step, steps_per_hour, config)

        occupant_window_decision = occupant_agent.decide_window_opening(
            step=step,
            steps_per_hour=steps_per_hour,
            occupants=occupants,
            co2=co2,
            humidity=humidity,
            indoor_temp=config.indoor_temp_c,
            outdoor_temp=config.outdoor_temp_c,
            outdoor_humidity=config.outdoor_humidity_pct,
            enabled=window_enabled,
            behavior=occupant_behavior,
        )

        window_open = window_agent.is_open(occupant_window_decision)

        # 🔥 MPC (CORRETTO)
        action = choose_action_mpc(
            co2=co2,
            humidity=humidity,
            occupants=occupants,
            activity=activity,
            window_open=window_open,
            wall_moisture=wall_moisture,
            config=config,
            environment_agent=environment_agent,
        )

        vmc_level = action["vmc"]
        dehumidifier_on = action["dehum"]

        # Energia
        step_cost = energy_agent.step_cost(vmc_level, dehumidifier_on, config)
        cumulative_cost += step_cost

        # Evoluzione ambiente
        co2, humidity, wall_moisture = environment_agent.evolve(
            co2=co2,
            humidity=humidity,
            occupants=occupants,
            activity=activity,
            vmc_level=vmc_level,
            dehumidifier_on=dehumidifier_on,
            window_open=window_open,
            config=config,
            wall_moisture=wall_moisture,
        )

        # Salvataggio dati
        rows.append(
            {
                "ora": hour,
                "occupanti_attuali": occupants,
                "attivita": activity,
                "co2_ppm": co2,
                "umidita_pct": humidity,
                "umidita_massa_edificio_pct": wall_moisture,
                "vmc": vmc_level,
                "deumidificatore": dehumidifier_on,
                "finestra_aperta": window_open,
                "decisione_occupante_finestra": occupant_window_decision,
                "stato_filtro": filter_status,
                "efficienza_filtro": config.filter_efficiency,
                "costo_step_eur": step_cost,
                "costo_cumulato_eur": cumulative_cost,
            }
        )

    return pd.DataFrame(rows)


# =========================================================
# Streamlit UI
# =========================================================

st.set_page_config(page_title="VMC Multi-Agent Simulator", layout="wide")

st.title("VMC Multi-Agent Simulator")
st.caption("MVP multi-agente: VMC, CO₂, umidità, occupanti, finestra, deumidificazione e costo energetico")

with st.sidebar:
    st.header("Parametri")

    strategy = st.selectbox(
    "Strategia di controllo",
    ["Bilanciata", "Comfort aggressivo", "Risparmio energetico", "Intelligente"]
    )

    hours = st.slider("Durata simulazione (ore)", 6, 72, 24)
    timestep_minutes = st.selectbox("Step temporale (minuti)", [1, 5, 10, 15], index=1)

    room_volume_m3 = st.number_input(
        "Volume ambiente (m³)",
        min_value=30.0,
        max_value=1000.0,
        value=120.0,
        step=10.0,
    )

    outdoor_humidity_pct = st.slider("Umidità esterna (%)", 20, 100, 65)
    outdoor_temp = st.slider("Temperatura esterna (°C)", -10, 40, 10)
    indoor_temp = st.slider("Temperatura interna (°C)", 15, 30, 22)

    electricity_price = st.number_input(
        "Prezzo energia (€/kWh)",
        min_value=0.05,
        max_value=1.00,
        value=0.30,
        step=0.01,
    )

    st.subheader("Occupanti")
    manual_occupants_enabled = st.checkbox("Forza numero occupanti", value=False)
    manual_occupants = st.slider("Numero occupanti (manuale)", 0, 10, 2)

    st.subheader("Filtro VMC")
    filter_status = st.selectbox(
        "Stato filtro",
        ["Pulito", "Medio", "Sporco"],
    )

    st.subheader("Finestra")
    window_enabled = st.checkbox("Consenti apertura finestra da parte degli occupanti", value=True)
    occupant_behavior = st.selectbox(
        "Comportamento occupante",
        ["Normale", "Prudente", "Impulsivo"],
    )
    window_extra_airflow = st.slider("Ricambio extra finestra aperta (m³/h)", 100, 1000, 450)

    st.subheader("Soglie")
    co2_warning = st.slider("Soglia CO₂ comfort (ppm)", 700, 1500, 1000)
    humidity_warning = st.slider("Soglia umidità comfort (%)", 45, 75, 60)

    st.subheader("Massa edificio")
    moisture_mass_strength = st.slider(
        "Inerzia igroscopica edificio",
        0.00,
        0.30,
        0.08,
        0.01,
    )
    initial_wall_moisture = st.slider("Umidità iniziale massa edificio (%)", 30, 80, 55)

    st.subheader("Eventi umidità")
    shower_duration = st.slider("Durata doccia (minuti)", 5, 60, 30)
    shower_total_humidity = st.slider("Umidità totale prodotta dalla doccia (%)", 1, 25, 12)
    cooking_duration = st.slider("Durata cucina (minuti)", 5, 90, 30)
    cooking_total_humidity = st.slider("Umidità totale prodotta dalla cucina (%)", 1, 20, 7)

config = SimulationConfig(
    hours=hours,
    timestep_minutes=timestep_minutes,
    room_volume_m3=room_volume_m3,
    outdoor_humidity_pct=outdoor_humidity_pct,
    outdoor_temp_c=outdoor_temp,
    indoor_temp_c=indoor_temp,
    electricity_price_eur_kwh=electricity_price,
    window_extra_airflow_m3h=window_extra_airflow,
    co2_warning_ppm=co2_warning,
    humidity_warning_pct=humidity_warning,
    moisture_mass_strength=moisture_mass_strength,
    initial_wall_moisture_pct=initial_wall_moisture,
    shower_duration_minutes=shower_duration,
    shower_humidity_total_pct=shower_total_humidity,
    cooking_duration_minutes=cooking_duration,
    cooking_humidity_total_pct=cooking_total_humidity,
)

df = run_simulation(
    config=config,
    strategy=strategy,
    window_enabled=window_enabled,
    occupant_behavior=occupant_behavior,
    manual_occupants_enabled=manual_occupants_enabled,
    manual_occupants=manual_occupants,
    filter_status=filter_status,
)

# Metriche principali
col1, col2, col3, col4 = st.columns(4)
col1.metric("CO₂ media", f"{df['co2_ppm'].mean():.0f} ppm")
col2.metric("Umidità media", f"{df['umidita_pct'].mean():.1f}%")
col3.metric("Costo totale", f"€ {df['costo_cumulato_eur'].iloc[-1]:.2f}")
col4.metric("Ore deumidificatore ON", f"{df['deumidificatore'].sum() * config.timestep_minutes / 60:.1f} h")

col5, col6, col7, col8 = st.columns(4)
col5.metric("Ore finestra aperta", f"{df['finestra_aperta'].sum() * config.timestep_minutes / 60:.1f} h")
col6.metric("Picco CO₂", f"{df['co2_ppm'].max():.0f} ppm")
col7.metric("Occupanti medi", f"{df['occupanti_attuali'].mean():.1f}")
col8.metric("Efficienza filtro", f"{df['efficienza_filtro'].iloc[-1] * 100:.0f}%")

st.divider()

# Grafico CO2
st.subheader("Andamento CO₂")
fig1, ax1 = plt.subplots()
ax1.plot(df["ora"], df["co2_ppm"])
ax1.axhline(config.co2_warning_ppm, linestyle="--")
ax1.set_xlabel("Ora")
ax1.set_ylabel("CO₂ ppm")
st.pyplot(fig1)

# Grafico umidità
st.subheader("Andamento umidità")
fig2, ax2 = plt.subplots()
ax2.plot(df["ora"], df["umidita_pct"], label="Aria interna")
ax2.plot(df["ora"], df["umidita_massa_edificio_pct"], label="Massa edificio")
ax2.axhline(config.humidity_warning_pct, linestyle="--")
ax2.set_xlabel("Ora")
ax2.set_ylabel("Umidità %")
ax2.legend()
st.pyplot(fig2)

# Grafico costo
st.subheader("Costo cumulato energia")
fig3, ax3 = plt.subplots()
ax3.plot(df["ora"], df["costo_cumulato_eur"])
ax3.set_xlabel("Ora")
ax3.set_ylabel("€")
st.pyplot(fig3)

# Grafico occupanti
st.subheader("Occupanti")
fig4, ax4 = plt.subplots()
ax4.plot(df["ora"], df["occupanti_attuali"])
ax4.set_xlabel("Ora")
ax4.set_ylabel("Numero occupanti")
st.pyplot(fig4)

# Grafico finestra
st.subheader("Finestra aperta")
fig5, ax5 = plt.subplots()
ax5.plot(df["ora"], df["finestra_aperta"].astype(int))
ax5.set_xlabel("Ora")
ax5.set_ylabel("0 = chiusa, 1 = aperta")
st.pyplot(fig5)

st.subheader("Registro simulazione")
st.dataframe(df, use_container_width=True)

csv = df.to_csv(index=False).encode("utf-8")
st.download_button(
    label="Scarica risultati CSV",
    data=csv,
    file_name="vmc_multi_agent_results.csv",
    mime="text/csv",
)
