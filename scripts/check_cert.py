from app.services.analyzer.network import probe_domain

info, _signals = probe_domain("vylora.lat")
print(f"Domain: {info.domain}")
print(f"Registered: {info.registered_at}")
print(f"Age days: {info.age_days}")
print(f"Cert issuer: {info.cert_issuer}")
print(f"Cert valid days remaining: {info.cert_valid_days}")