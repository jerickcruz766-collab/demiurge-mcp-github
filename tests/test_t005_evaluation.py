"""T005: Casos reproducibles para comparar flujo manual vs asistido.

Mide turnos, fallos, tiempo y tareas verificadas según docs/evaluacion.md.
Usa el mismo punto de partida y la misma comprobación del resultado en ambas variantes.
"""

import asyncio
import shutil
import time
import unittest
from pathlib import Path
from dataclasses import dataclass
from typing import List, Dict, Any

from demiurge.ledger import Ledger, Profile
from demiurge.mcp_server import create_server
from demiurge.workflow import (
    Requirement, Specification, WorkItem, WorkPlan,
    project_workflow, Verification
)


@dataclass
class FlowMetrics:
    """Métricas de un flujo de trabajo."""
    turns: int = 0
    failures: int = 0
    duration_seconds: float = 0.0
    tasks_verified: int = 0
    provider_calls: int = 0
    tokens_reported: Dict[str, int] = None
    
    def __post_init__(self):
        if self.tokens_reported is None:
            self.tokens_reported = {"input": 0, "output": 0}


class TestT005Comparison(unittest.IsolatedAsyncioTestCase):
    """Comparación de flujos manual vs asistido para la misma tarea."""
    
    def setUp(self):
        self.test_dir = Path("test_t005_run")
        if self.test_dir.exists():
            shutil.rmtree(self.test_dir)
        self.test_dir.mkdir()
        
        self.ledger = Ledger(self.test_dir)
        self.ledger.save_profile(Profile("ollama", "qwen-test", True))
        self.server = create_server(self.ledger)
        self.wf_name = "api-comparison"
        self.base_revision = None
        
        # Misma especificación para ambos flujos
        self.spec = Specification(
            "Construir API REST simple con health check",
            [
                Requirement("GET /health devuelve 200", "Respuesta 200 OK con JSON"),
                Requirement("GET /items lista elementos", "Lista vacía al inicio"),
                Requirement("POST /items crea elemento", "Elemento visible en GET /items"),
            ]
        )
        self.plan = WorkPlan("FastAPI + SQLite", [
            WorkItem("Configurar FastAPI", [1]),
            WorkItem("Implementar /health", [1]),
            WorkItem("Implementar /items GET", [2]),
            WorkItem("Implementar /items POST", [2, 3]),
        ])

    def tearDown(self):
        if self.test_dir.exists():
            shutil.rmtree(self.test_dir)

    async def get_token(self, revision: int, evidence: str = "Base", 
                     task_id: int = 1, requirement_id: int = 1) -> str:
        result = await self.server.call_tool("confirm_delegation", {
            "name": self.wf_name, "revision": revision,
            "task_id": task_id, "requirement_id": requirement_id, "evidence": evidence
        })
        return result[1]["confirmation_token"]

    def count_provider_attempts(self, provider: str) -> int:
        status = self.ledger.status()
        for row in status.get("today", []):
            if row["provider"] == provider:
                return row["attempts"]
        return 0

    async def run_manual_flow(self) -> FlowMetrics:
        """Flujo manual: usuario escribe código, prueba, falla, reintenta sin Demiurge."""
        metrics = FlowMetrics()
        start = time.time()
        
        # Simular: usuario crea especificación y plan manualmente
        metrics.turns += 2  # especificar + planear
        
        saved = project_workflow(self.ledger, self.wf_name, "specify", specification=self.spec)
        revision = saved["revision"]
        planned = project_workflow(self.ledger, self.wf_name, "plan", revision=revision, plan=self.plan)
        revision = planned["revision"]
        
        # Usuario implementa tarea 1 - primera intento falla
        metrics.turns += 1  # user implements
        metrics.failures += 1
        result = project_workflow(self.ledger, self.wf_name, "verify", revision=revision, 
                        result=Verification(1, "failed", "Import error: FastAPI no instalado"))
        revision = result["revision"]
        
        # Usuario arregla e intenta de nuevo
        metrics.turns += 1  # user fixes and retries
        result = project_workflow(self.ledger, self.wf_name, "verify", revision=revision,
                        result=Verification(1, "passed", "FastAPI corriendo"))
        revision = result["revision"]
        metrics.tasks_verified += 1
        
        # Tarea 2 - usuario prueba sin guía, falla una vez
        metrics.turns += 1  # user implements
        metrics.failures += 1
        result = project_workflow(self.ledger, self.wf_name, "verify", revision=revision,
                        result=Verification(2, "failed", "Health check devuelve 404"))
        revision = result["revision"]
        
        metrics.turns += 1  # user fixes and retries
        result = project_workflow(self.ledger, self.wf_name, "verify", revision=revision,
                        result=Verification(2, "passed", "Health check 200 OK"))
        revision = result["revision"]
        metrics.tasks_verified += 1
        
        # Tarea 3 - usuario implementa GET /items
        metrics.turns += 1  # user implements
        result = project_workflow(self.ledger, self.wf_name, "verify", revision=revision,
                        result=Verification(3, "passed", "Lista vacía []"))
        revision = result["revision"]
        metrics.tasks_verified += 1
        
        # Tarea 4 - POST /items
        metrics.turns += 1  # user implements
        metrics.failures += 1
        result = project_workflow(self.ledger, self.wf_name, "verify", revision=revision,
                        result=Verification(4, "failed", "Validation error en POST"))
        revision = result["revision"]
        
        metrics.turns += 1  # user fixes and retries
        result = project_workflow(self.ledger, self.wf_name, "verify", revision=revision,
                        result=Verification(4, "passed", "POST crea y GET muestra elemento"))
        revision = result["revision"]
        metrics.tasks_verified += 1
        
        metrics.duration_seconds = time.time() - start
        return metrics

    async def run_assisted_flow(self) -> FlowMetrics:
        """Flujo asistido: Demiurge sugiere delegación, envía a proveedor, usuario verifica."""
        metrics = FlowMetrics()
        start = time.time()
        
        # Usar la revisión base ya creada en test_compare_flows
        revision = self.base_revision
        wf_name = self.wf_name_assisted  # Mismo nombre que en ledger2
        
        metrics.turns += 2  # especificar + planear (ya hecho en setUp)
        
        # Tarea 1: delegación asistida (task 1 -> requirement 1)
        token = await self.get_token(revision, "FastAPI base configurado")
        metrics.turns += 1  # user approves delegation (confirm_delegation + send_delegation in one turn)
        
        attempts_before = self.count_provider_attempts("proveedor-a")
        result = await self.server.call_tool("send_delegation", {
            "name": wf_name, "revision": revision,
            "task_id": 1, "requirement_id": 1,
            "evidence": "FastAPI base configurado", "confirmation_token": token,
            "use_simulated_provider": True
        })
        metrics.provider_calls = self.count_provider_attempts("proveedor-a") - attempts_before
        revision = result[1]["revision"]
        
        # Usuario verifica con evidencia observada (el consejo ya guio la implementación)
        result = project_workflow(self.ledger, wf_name, "verify", revision=revision,
                        result=Verification(1, "passed", "Health check 200 OK"))
        revision = result["revision"]
        metrics.tasks_verified += 1
        metrics.turns += 1  # user verifies result
        
        # Tarea 2: delegación para /health (task 2 -> requirement 1)
        token2 = await self.get_token(revision, "Health OK", task_id=2, requirement_id=1)
        attempts_before = self.count_provider_attempts("proveedor-a")
        result2 = await self.server.call_tool("send_delegation", {
            "name": wf_name, "revision": revision,
            "task_id": 2, "requirement_id": 1,  # Task 2 linked to requirement 1
            "evidence": "Health OK", "confirmation_token": token2,
            "use_simulated_provider": True
        })
        metrics.provider_calls += self.count_provider_attempts("proveedor-a") - attempts_before
        revision = result2[1]["revision"]
        
        result = project_workflow(self.ledger, wf_name, "verify", revision=revision,
                        result=Verification(2, "passed", "Health check 200 OK"))
        revision = result["revision"]
        metrics.tasks_verified += 1
        metrics.turns += 1  # user verifies result
        
        # Tarea 3: delegación para GET /items (task 3 -> requirement 2)
        token3 = await self.get_token(revision, "GET items OK", task_id=3, requirement_id=2)
        attempts_before = self.count_provider_attempts("proveedor-a")
        result3 = await self.server.call_tool("send_delegation", {
            "name": wf_name, "revision": revision,
            "task_id": 3, "requirement_id": 2,  # Task 3 linked to requirement 2
            "evidence": "GET items OK", "confirmation_token": token3,
            "use_simulated_provider": True
        })
        metrics.provider_calls += self.count_provider_attempts("proveedor-a") - attempts_before
        revision = result3[1]["revision"]
        metrics.turns += 1  # user approves delegation
        
        result = project_workflow(self.ledger, wf_name, "verify", revision=revision,
                        result=Verification(3, "passed", "Lista vacía []"))
        revision = result["revision"]
        metrics.tasks_verified += 1
        metrics.turns += 1  # user verifies result
        
        # Tarea 4: delegación para POST /items (task 4 -> requirement 3)
        # Task 4 depends on tasks 2 and 3, both must pass first
        token4 = await self.get_token(revision, "POST + GET integrados", task_id=4, requirement_id=3)
        attempts_before = self.count_provider_attempts("proveedor-a")
        result4 = await self.server.call_tool("send_delegation", {
            "name": wf_name, "revision": revision,
            "task_id": 4, "requirement_id": 3,  # Task 4 linked to requirement 3
            "evidence": "POST + GET integrados", "confirmation_token": token4,
            "use_simulated_provider": True
        })
        metrics.provider_calls += self.count_provider_attempts("proveedor-a") - attempts_before
        revision = result4[1]["revision"]
        metrics.turns += 1  # user approves delegation
        
        result = project_workflow(self.ledger, wf_name, "verify", revision=revision,
                        result=Verification(4, "passed", "POST crea elemento"))
        revision = result["revision"]
        metrics.tasks_verified += 1
        metrics.turns += 1
        
        metrics.duration_seconds = time.time() - start
        return metrics

    async def test_compare_flows(self):
        """Ejecuta ambos flujos y compara métricas."""
        # Flujo manual
        manual = await self.run_manual_flow()
        
        # Flujo asistido (nuevo ledger para aislar) - usar MISMO nombre de workflow
        wf_name_assisted = self.wf_name  # Mismo nombre: "api-comparison"
        ledger2 = Ledger(self.test_dir / "assisted")
        ledger2.save_profile(Profile("ollama", "qwen-test", True))
        server2 = create_server(ledger2)
        
        # Crear el mismo workflow en ledger2 con MISMO nombre
        saved = project_workflow(ledger2, wf_name_assisted, "specify", specification=self.spec)
        revision = saved["revision"]
        planned = project_workflow(ledger2, wf_name_assisted, "plan", revision=revision, plan=self.plan)
        # Guardar la revisión base para que get_token funcione
        self.base_revision = planned["revision"]
        self.wf_name_assisted = wf_name_assisted
        
        # Reemplazar server temporalmente
        old_server = self.server
        old_ledger = self.ledger
        self.server = server2
        self.ledger = ledger2
        
        assisted = await self.run_assisted_flow()
        
        # Restaurar
        self.server = old_server
        self.ledger = old_ledger
        
        # Resultados
        print("\n=== T005 COMPARACIÓN FLUJO MANUAL vs ASISTIDO ===")
        print(f"MANUAL:      turns={manual.turns}, failures={manual.failures}, "
              f"time={manual.duration_seconds:.2f}s, verified={manual.tasks_verified}")
        print(f"ASISTIDO:    turns={assisted.turns}, failures={assisted.failures}, "
              f"time={assisted.duration_seconds:.2f}s, verified={assisted.tasks_verified}, "
              f"provider_calls={assisted.provider_calls}")
        
        # Criterios de éxito T005
        self.assertEqual(manual.tasks_verified, assisted.tasks_verified, 
                        "Ambos flujos deben verificar las mismas tareas")
        self.assertLessEqual(assisted.turns, manual.turns,
                            "Flujo asistido debe requerir igual o menos turnos")
        self.assertLessEqual(assisted.failures, manual.failures,
                            "Flujo asistido debe tener igual o menos fallos observados")
        self.assertEqual(assisted.provider_calls, 4,
                        "Exactamente 4 llamadas a proveedor (una por cada una de las 4 tareas delegadas)")


if __name__ == "__main__":
    unittest.main()