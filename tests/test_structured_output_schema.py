from src.agent.output_schemas import ExtendedAgentAnswer
from src.agent.specialist_agents import OptimizedQuery


def _assert_all_objects_are_closed(schema_node):
    if isinstance(schema_node, dict):
        node_type = schema_node.get("type")
        if node_type == "object":
            assert schema_node.get("additionalProperties") is False
        for value in schema_node.values():
            _assert_all_objects_are_closed(value)
    elif isinstance(schema_node, list):
        for item in schema_node:
            _assert_all_objects_are_closed(item)


def test_extended_agent_answer_schema_is_strict_json_schema_compatible():
    schema = ExtendedAgentAnswer.model_json_schema()

    # Root object must be closed for OpenAI strict structured outputs.
    assert schema.get("additionalProperties") is False

    defs = schema.get("$defs", {})
    assert defs.get("BlogItem", {}).get("additionalProperties") is False
    assert defs.get("OutputProductSchema", {}).get("additionalProperties") is False
    assert defs.get("TechnicalDataEntry", {}).get("additionalProperties") is False

    # Guard rail: nenhum objeto pode ficar "aberto" no schema.
    _assert_all_objects_are_closed(schema)


def test_optimizer_query_schema_is_strict_json_schema_compatible():
    schema = OptimizedQuery.model_json_schema()
    assert schema.get("additionalProperties") is False
