import asyncio
import os
import sys
import unittest
from unittest.mock import AsyncMock, Mock, patch


# Add the project root to the Python path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../..")))

from infrastructure.deployment import (
    DeploymentConfig,
    DeploymentEnvironment,
    DeploymentManager,
    DeploymentType,
)
from infrastructure.distributed_coordinator import DistributedCoordinator
from infrastructure.distributed_event_bus import (
    DistributedEventBus,
    MockRedisBroker,
)
from infrastructure.fast_forward_engine import FastForwardEngine
from infrastructure.llm_batcher import LLMBatcher
from infrastructure.performance_monitor import PerformanceMonitor
from infrastructure.resource_manager import ResourceManager


class TestDistributedEventBus(unittest.IsolatedAsyncioTestCase):
    """Test suite for the DistributedEventBus class."""

    def setUp(self):
        """Set up test fixtures before each test method."""
        self.broker = MockRedisBroker()
        self.event_bus = DistributedEventBus(self.broker)

    def test_event_bus_initialization(self):
        """Test that the event bus initializes correctly."""
        self.assertIsNotNone(self.event_bus)
        self.assertEqual(self.event_bus._broker, self.broker)
        self.assertEqual(len(self.event_bus._subscriptions), 0)

    async def test_event_bus_start_stop(self):
        """Test starting and stopping the event bus."""
        await self.event_bus.start()
        self.assertTrue(self.event_bus._running)

        await self.event_bus.stop()
        self.assertFalse(self.event_bus._running)

    async def test_publish_and_subscribe(self):
        """Test publishing and subscribing to events."""
        await self.event_bus.start()

        # Set up a mock handler
        received_events = []

        async def mock_handler(event_data):
            received_events.append(event_data)

        # Subscribe to an event type
        await self.event_bus.subscribe_to_event("test_event", mock_handler)

        # Publish an event
        test_data = {"message": "test"}
        await self.event_bus.publish_event("test_event", test_data)

        # Awaiting publication includes async subscribers. A second pass through
        # the same broker must not invoke a local handler twice.
        await asyncio.sleep(0)
        expected = {"event_type": "test_event", "event_data": test_data}
        self.assertEqual(received_events, [expected])
        self.assertEqual(list(self.broker.get_queue("test_event")), [expected])
        await self.event_bus.stop()

    async def test_two_clients_share_one_broker_without_local_echo(self):
        peer = DistributedEventBus(self.broker)
        local, remote = AsyncMock(), AsyncMock()
        await self.event_bus.subscribe_to_event("one", local)
        await self.event_bus.subscribe_to_event("one", local)
        await peer.subscribe_to_event("one", remote)
        event = {"event_type": "one", "event_data": {"number": 42}}
        await self.event_bus.publish_event("one", event)
        local.assert_awaited_once_with(event)
        remote.assert_awaited_once_with(event)
        self.event_bus.unsubscribe("one", local)
        await peer.publish_event("one", event)
        self.assertEqual(local.await_count, 1)
        self.assertEqual(remote.await_count, 2)
        self.assertEqual(list(self.broker.get_queue("one")), [event, event])

    def test_sync_delivery_with_and_without_broker(self):
        for bus in [DistributedEventBus(), self.event_bus]:
            receiver = Mock()
            bus.subscribe("test", receiver)
            bus.publish("test", 7)
            receiver.assert_called_once_with({"event_type": "test", "event_data": 7})

    async def test_create_partition(self):
        """Test creating partitions."""
        await self.event_bus.start()

        # Create a partition
        await self.event_bus.create_partition("test_partition", ["agent1", "agent2"])

        # Verify the partition was created
        self.assertIn("test_partition", self.event_bus._partitions)
        self.assertEqual(
            self.event_bus._partitions["test_partition"], ["agent1", "agent2"]
        )

        await self.event_bus.stop()

    async def test_register_worker(self):
        """Test registering workers."""
        await self.event_bus.start()

        # Register a worker
        capabilities = {"model": "gpt-4", "max_tokens": 1000}
        await self.event_bus.register_worker("worker1", capabilities)

        # Verify the worker was registered
        self.assertIn("worker1", self.event_bus._workers)
        worker = self.event_bus._workers["worker1"]
        self.assertEqual(worker["capabilities"], capabilities)
        self.assertGreater(worker["registered_at"], 0)

        await self.event_bus.stop()


class TestDistributedCoordinator(unittest.IsolatedAsyncioTestCase):
    """Test suite for the DistributedCoordinator class."""

    def setUp(self):
        """Set up test fixtures before each test method."""
        self.event_bus = Mock()
        self.simulation_config = Mock(
            tick_interval_seconds=0.01, coordinator_ack_timeout_seconds=3.0
        )
        self.coordinator = DistributedCoordinator(
            self.event_bus, self.simulation_config
        )

    async def test_coordinator_initialization(self):
        """Test that the coordinator initializes correctly."""
        self.assertIsNotNone(self.coordinator)
        self.assertEqual(self.coordinator._distributed_event_bus, self.event_bus)
        self.assertEqual(self.coordinator.simulation_config, self.simulation_config)
        self.assertEqual(len(self.coordinator._workers), 0)

    async def test_coordinator_start_stop(self):
        """Test starting and stopping the coordinator."""
        # Mock the event bus methods
        self.event_bus.subscribe_to_event = AsyncMock()
        self.event_bus.publish_event = AsyncMock()

        await self.coordinator.start()
        self.assertTrue(self.coordinator._running)

        await self.coordinator.stop()
        self.assertFalse(self.coordinator._running)

    async def test_spawn_worker(self):
        """Test spawning workers."""
        # Mock the event bus methods
        self.event_bus.subscribe_to_event = AsyncMock()
        self.event_bus.publish_event = AsyncMock()

        await self.coordinator.start()

        # Spawn a worker
        partition_config = {"partition_id": "test_partition", "agents": ["agent1"]}
        worker_id = await self.coordinator.spawn_worker(partition_config)

        # Verify the worker was spawned
        self.assertIsNotNone(worker_id)
        self.assertIn(worker_id, self.coordinator._workers)

        await self.coordinator.stop()

    async def test_coordinate_tick_progression(self):
        """A tick advances only after every registered worker acknowledges it."""
        advanced = asyncio.Event()

        async def observe(topic, payload, target_partition=None):
            if topic == "GlobalTickAdvanceEvent":
                advanced.set()

        self.event_bus.publish_event = AsyncMock(side_effect=observe)
        workers = [
            await self.coordinator.spawn_worker({"partition_id": str(i)})
            for i in range(2)
        ]
        await self.coordinator._handle_tick_acknowledgement(
            {"worker_id": workers[0], "tick_number": 0}
        )
        await self.coordinator.start()
        try:
            await asyncio.sleep(0)
            self.assertFalse(advanced.is_set())
            await self.coordinator._handle_tick_acknowledgement(
                {"worker_id": workers[1], "tick_number": 0}
            )
            await asyncio.wait_for(advanced.wait(), timeout=2)
            self.event_bus.publish_event.assert_any_await(
                "GlobalTickAdvanceEvent", {"new_tick_number": 1}, target_partition=None
            )
        finally:
            await self.coordinator.stop()

    async def test_aggregate_simulation_results(self):
        """The coordinator returns the collected results and clears its pending buffer."""
        expected = [{"profit": 1000}, {"profit": 1500}]
        self.coordinator._aggregated_results.extend(expected)
        self.assertEqual(
            await self.coordinator.aggregate_simulation_results(), expected
        )
        self.assertEqual(await self.coordinator.aggregate_simulation_results(), [])


class TestFastForwardEngine(unittest.IsolatedAsyncioTestCase):
    """Test suite for the FastForwardEngine class."""

    def setUp(self):
        """Set up test fixtures before each test method."""
        self.event_bus = Mock()
        self.simulation_orchestrator = Mock()
        self.engine = FastForwardEngine(self.event_bus, self.simulation_orchestrator)

    async def test_engine_initialization(self):
        """Test that the engine initializes correctly."""
        self.assertIsNotNone(self.engine)
        self.assertEqual(self.engine._event_bus, self.event_bus)
        self.assertEqual(
            self.engine._simulation_orchestrator, self.simulation_orchestrator
        )
        self.assertEqual(len(self.engine._agent_activities), 0)

    async def test_engine_start_stop(self):
        """Test starting and stopping the engine."""
        # Mock the event bus methods
        self.event_bus.subscribe_to_event = AsyncMock()

        await self.engine.start()
        self.assertTrue(self.engine._running)

        await self.engine.stop()
        self.assertFalse(self.engine._running)

    async def test_fast_forward_to_tick(self):
        """Test fast forwarding to a specific tick."""
        # Mock the event bus methods
        self.event_bus.subscribe_to_event = AsyncMock()

        await self.engine.start()

        # Mock the simulation orchestrator
        self.simulation_orchestrator.get_current_tick = Mock(return_value=10)
        self.simulation_orchestrator.set_tick = AsyncMock()

        # Fast forward to tick 50
        await self.engine.fast_forward_to_tick(50)

        # Verify the orchestrator was called
        self.simulation_orchestrator.set_tick.assert_called_once_with(50)

        await self.engine.stop()


class TestLLMBatcher(unittest.IsolatedAsyncioTestCase):
    """Test suite for the LLMBatcher class."""

    def setUp(self):
        """Set up test fixtures before each test method."""
        self.batcher = LLMBatcher()

    async def test_batcher_initialization(self):
        """Test that the batcher initializes correctly."""
        self.assertIsNotNone(self.batcher)
        self.assertEqual(len(self.batcher._pending_requests), 0)
        self.assertEqual(self.batcher.max_batch_size, 10)
        self.assertEqual(self.batcher.batch_timeout_ms, 500)

    async def test_batcher_start_stop(self):
        """Test starting and stopping the batcher."""
        await self.batcher.start()
        self.assertTrue(self.batcher._running)

        await self.batcher.stop()
        self.assertFalse(self.batcher._running)

    async def test_add_request(self):
        """Test adding requests to the batcher."""
        await self.batcher.start()

        # Create a mock callback
        callback = Mock()

        # Add a request
        self.batcher.add_request("req1", "Test prompt", "gpt-4", callback)

        # Verify the request was added
        self.assertEqual(len(self.batcher._pending_requests), 1)
        self.assertIn("req1", self.batcher._pending_requests)

        await self.batcher.stop()

    async def test_set_batch_parameters(self):
        """Test setting batch parameters."""
        self.batcher.set_batch_parameters(
            max_size=20, timeout_ms=200, similarity_threshold=0.8
        )

        self.assertEqual(self.batcher.max_batch_size, 20)
        self.assertEqual(self.batcher.batch_timeout_ms, 200)
        self.assertEqual(self.batcher.similarity_threshold, 0.8)


class TestPerformanceMonitor(unittest.IsolatedAsyncioTestCase):
    """Test suite for the PerformanceMonitor class."""

    def setUp(self):
        """Set up test fixtures before each test method."""
        self.monitor = PerformanceMonitor()

    async def test_monitor_initialization(self):
        """Test that the monitor initializes correctly."""
        self.assertIsNotNone(self.monitor)
        self.assertEqual(len(self.monitor._metrics_history), 0)

    async def test_monitor_start_stop(self):
        """Test starting and stopping the monitor."""
        await self.monitor.start()
        self.assertTrue(self.monitor._monitoring)

        await self.monitor.stop()
        self.assertFalse(self.monitor._monitoring)

    def test_monitor_system_resources(self):
        """Test monitoring system resources."""
        # Mock psutil functions
        with (
            patch("psutil.cpu_percent") as mock_cpu,
            patch("psutil.virtual_memory") as mock_memory,
            patch("psutil.disk_usage") as mock_disk,
        ):
            mock_cpu.return_value = 50.0
            mock_memory.return_value = Mock(percent=60.0)
            mock_disk.return_value = Mock(percent=30.0)

            metrics = self.monitor.monitor_system_resources()

            self.assertEqual(metrics["cpu_percent"], 50.0)
            self.assertEqual(metrics["memory_percent"], 60.0)
            self.assertEqual(metrics["disk_percent"], 30.0)

    def test_detect_bottlenecks(self):
        """Test detecting bottlenecks."""
        # Create metrics with bottlenecks
        metrics = {"cpu_percent": 90.0, "memory_percent": 85.0, "disk_percent": 40.0}

        bottlenecks = self.monitor.detect_bottlenecks(metrics)

        self.assertIn("High CPU usage", bottlenecks)
        self.assertIn("High memory usage", bottlenecks)

    def test_suggest_optimizations(self):
        """Test suggesting optimizations."""
        bottlenecks = ["High CPU usage", "High memory usage"]

        optimizations = self.monitor.suggest_optimizations(bottlenecks)

        self.assertIn("Consider scaling horizontally", optimizations)
        self.assertIn("Optimize memory usage", optimizations)


class TestResourceManager(unittest.TestCase):
    """Test suite for the ResourceManager class."""

    def setUp(self):
        """Set up test fixtures before each test method."""
        self.resource_manager = ResourceManager()

    def test_resource_manager_initialization(self):
        """Test that the resource manager initializes correctly."""
        self.assertIsNotNone(self.resource_manager)
        self.assertEqual(len(self.resource_manager._token_budgets), 0)
        self.assertEqual(self.resource_manager._global_token_cap, 1000000)

    def test_set_token_budget(self):
        """Test setting token budgets."""
        self.resource_manager.set_token_budget("agent1", 10000)

        self.assertEqual(self.resource_manager._token_budgets["agent1"], 10000)

    def test_set_global_token_cap(self):
        """Test setting global token cap."""
        self.resource_manager.set_global_token_cap(500000)

        self.assertEqual(self.resource_manager._global_token_cap, 500000)

    def test_allocate_tokens(self):
        """Test allocating tokens."""
        self.resource_manager.set_token_budget("agent1", 10000)

        # Allocate tokens
        result = self.resource_manager.allocate_tokens("agent1", "general", 1000)

        self.assertTrue(result)
        self.assertEqual(self.resource_manager._token_usage["agent1"], 1000)

    def test_record_llm_cost(self):
        """Test recording LLM costs."""
        self.resource_manager.record_llm_cost("gpt-4", 0.02, 1000)

        self.assertEqual(self.resource_manager._llm_costs["gpt-4"]["total_cost"], 0.02)
        self.assertEqual(
            self.resource_manager._llm_costs["gpt-4"]["total_tokens"], 1000
        )

    def test_get_current_token_usage(self):
        """Test getting current token usage."""
        self.resource_manager.set_token_budget("agent1", 10000)
        self.resource_manager.allocate_tokens("agent1", "general", 1000)

        usage = self.resource_manager.get_current_token_usage("agent1")

        self.assertEqual(usage, 1000)

    def test_enforce_cost_limits(self):
        """Test enforcing cost limits."""
        self.resource_manager.set_global_token_cap(1000)
        self.resource_manager.record_llm_cost("gpt-4", 100.0, 1000)

        # This should raise an exception due to exceeding cost limits
        with self.assertRaises(Exception):
            self.resource_manager.enforce_cost_limits(50.0)


class TestDeploymentManager(unittest.IsolatedAsyncioTestCase):
    """Test suite for the async DeploymentManager class."""

    def setUp(self):
        """Set up test fixtures before each test method."""
        self.config = DeploymentConfig(
            environment=DeploymentEnvironment.LOCAL,
            deployment_type=DeploymentType.DOCKER_COMPOSE,
            resources={"limits": {"cpu": "2", "memory": "4GB"}},
        )
        self.deployment_manager = DeploymentManager()

    async def test_deployment_manager_initialization(self):
        """Test that the deployment manager initializes correctly."""
        self.assertIsNotNone(self.deployment_manager)
        self.assertTrue(hasattr(self.deployment_manager, "_deployments"))

    async def test_deploy_and_get_status(self):
        """Test creating a deployment and reading status."""
        deployment_id = await self.deployment_manager.deploy(
            {
                "name": "unit-test",
                "type": "benchmark",
                "resources": self.config.resources,
                "scaling": {"enabled": True, "min_instances": 1, "max_instances": 2},
            }
        )

        status = await self.deployment_manager.get_status(deployment_id)
        self.assertEqual(status["deployment_id"], deployment_id)
        self.assertEqual(status["name"], "unit-test")
        self.assertEqual(status["status"], "running")

    async def test_scale_deployment(self):
        """Test scaling an existing deployment."""
        deployment_id = await self.deployment_manager.deploy({"name": "scale-test"})
        result = await self.deployment_manager.scale(deployment_id, 3)

        status = await self.deployment_manager.get_status(deployment_id)
        self.assertTrue(result)
        self.assertEqual(status["status"], "running")
        self.assertEqual(status["scaling"]["max_instances"], 3)

    async def test_list_deployments(self):
        """Test listing deployments."""
        await self.deployment_manager.deploy({"name": "list-a"})
        await self.deployment_manager.deploy({"name": "list-b"})

        deployments = await self.deployment_manager.list_deployments()
        self.assertGreaterEqual(len(deployments), 2)

    async def test_teardown_deployment(self):
        """Test tearing down a deployment."""
        deployment_id = await self.deployment_manager.deploy({"name": "teardown-test"})
        result = await self.deployment_manager.teardown(deployment_id)

        status = await self.deployment_manager.get_status(deployment_id)
        self.assertTrue(result)
        self.assertEqual(status["status"], "terminated")


if __name__ == "__main__":
    unittest.main()
