import ipaddress


class ClientIp:
    @staticmethod
    def normalize(value):
        value = (value or '').strip()
        try:
            address = ipaddress.ip_address(value)
            mapped = getattr(address, 'ipv4_mapped', None)
            if mapped:
                return str(mapped)
            if address == ipaddress.ip_address('::1'):
                return '127.0.0.1'
        except ValueError:
            pass
        return value


__all__ = ['ClientIp']
