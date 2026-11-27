from __future__ import annotations

import unittest
from concurrent.futures import ThreadPoolExecutor

from atlas.integrations.grpc import ChannelFactory, GrpcClientOptions, GrpcChannelOptions


class GrpcE2ETest(unittest.TestCase):
    def test_named_channel_round_trip(self):
        try:
            import grpc
        except ImportError:
            self.skipTest("grpcio is an optional AtlasPY integration dependency")

        def echo(request, context):
            return b"echo:" + request

        handler = grpc.unary_unary_rpc_method_handler(
            echo,
            request_deserializer=lambda value: value,
            response_serializer=lambda value: value,
        )
        service = grpc.method_handlers_generic_handler("demo.Echo", {"Say": handler})
        server = grpc.server(ThreadPoolExecutor(max_workers=2))
        server.add_generic_rpc_handlers((service,))
        port = server.add_insecure_port("127.0.0.1:0")
        server.start()
        factory = ChannelFactory(GrpcClientOptions(channels={"local": GrpcChannelOptions(target=f"127.0.0.1:{port}")}))
        try:
            call = factory.channel("local").unary_unary("/demo.Echo/Say")
            self.assertEqual(call(b"ping"), b"echo:ping")
        finally:
            factory.close()
            server.stop(0)

