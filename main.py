from src.agent import AutoPilotAgent, CloudShieldAgent
from src.orchestrator import Orchestrator
from src.routing import shortest_path

cloudshield = CloudShieldAgent("CloudShield")
autopilot = AutoPilotAgent("AutoPilot")

print(cloudshield)
print(autopilot)


orch = Orchestrator()
orch.add_task(3, "Routine report")
orch.add_task(1, "Security breach!")
orch.add_task(2, "Dataset profiling done")

print(orch.next_task())
print(orch.next_task())
print(orch.next_task())


graph = {
    "CloudShield": ["Sentinel"],
    "Sentinel": ["CloudShield", "AutoPilot"],
    "AutoPilot": ["Sentinel"],
}

print(shortest_path(graph, "CloudShield", "AutoPilot"))
print(shortest_path(graph, "CloudShield", "UnknownAgent"))
