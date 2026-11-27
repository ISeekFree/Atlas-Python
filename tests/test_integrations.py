from __future__ import annotations

import unittest

from atlas.integrations.grpc import GrpcWebContextRequest, parse_config as parse_grpc
from atlas.integrations.mongo import MongoOptions, connect, parse_config as parse_mongo, compound_index, asc
from atlas.integrations.redis import KeyBuilder, parse_config as parse_redis, new_client


class IntegrationContractTest(unittest.TestCase):
    def test_mongo_nested_datastores_and_memory_crud(self):
        config = parse_mongo(
            """
            framework:
              mongo:
                enabled: true
                clusters:
                  primary:
                    uri: memory://primary
                    datastores:
                      catalog: {database: catalog_db}
            """
        )
        class Product:
            def mongo_datastore(self): return "catalog"
            def mongo_collection(self): return "products"
            def mongo_indexes(self): return [compound_index("uk_sku", asc("sku")).with_unique()]
        config.entities.append(Product())
        registry = connect(config)
        collection = registry.collection("products", "catalog")
        self.assertEqual(collection.indexes[0]["name"], "uk_sku")
        inserted = collection.insert_one({"sku": "A"})
        self.assertEqual(collection.find_one({"_id": inserted.inserted_id})["sku"], "A")

    def test_redis_key_builder_and_memory_client(self):
        self.assertEqual(KeyBuilder("demo").of("user:1"), "demo:user:1")
        client = new_client(parse_redis("enabled: true\nkey-prefix: 'demo:'"))
        client.set("k", "v")
        self.assertEqual(client.get("k"), "v")

    def test_grpc_config_and_metadata_request(self):
        config = parse_grpc("framework:\n  grpc:\n    server: {port: 19090}\n    client:\n      channels:\n        local: {target: static://127.0.0.1:19090}")
        self.assertEqual(config.server.port, 19090)
        request = GrpcWebContextRequest({"authorization": ["Bearer token"]}, ip="127.0.0.1")
        self.assertEqual(request.header("Authorization"), "Bearer token")

