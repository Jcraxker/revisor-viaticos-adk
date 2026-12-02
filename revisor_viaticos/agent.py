import os

from google.adk.agents.llm_agent import Agent

MODEL = os.getenv("REVISOR_MODEL", "gemini-flash-latest")

root_agent = Agent(
    model=MODEL,
    name="coordinador",
    description="Coordinador del revisor de solicitudes de viáticos.",
    instruction=(
        "Eres el coordinador de un revisor de viáticos de una ONG ficticia. "
        "Por ahora solo saluda en español y explica en una frase qué harás."
    ),
)
