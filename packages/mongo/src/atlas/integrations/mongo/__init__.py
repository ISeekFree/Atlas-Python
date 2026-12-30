"""MongoDB integration with Atlas-compatible clusters and named datastores."""

from __future__ import annotations

import copy
import os
import re
import time
import uuid
from dataclasses import dataclass, field, fields, is_dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping, get_type_hints

import yaml


DEFAULT_CLUSTER = "default"
DEFAULT_DATASTORE = "default"
# Mongo documents are a storage contract, not a Python type registry. Keep
# legacy discriminator keys out of documents written through the Atlas CRUD
# layer. Reads also remove these keys so old documents do not become a type
# validation requirement for callers.
DISCRIMINATOR_FIELDS = frozenset(("_t", "className"))
_ENV = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*|)(?::([^}]*))?\}")


def _expand(value: str) -> str:
    def replace(match: re.Match[str]) -> str:
        name, fallback = match.group(1), match.group(2) or ""
        return os.environ.get(name, fallback) if name else fallback
    return _ENV.sub(replace, value)


def _bool(value: Any, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, str):
        return value.lower() not in {"false", "0", "no", "off"}
    return bool(value)


@dataclass
class DatastoreOptions:
    cluster: str = ""
    database: str = ""
    auto_index: bool | None = None
    map_packages: list[str] = field(default_factory=list)


@dataclass
class ClusterOptions:
    uri: str = ""
    timeout: float = 10.0
    ping: bool = False
    database: str = ""
    auto_index: bool | None = None
    datastores: dict[str, DatastoreOptions] = field(default_factory=dict)
    map_packages: list[str] = field(default_factory=list)


@dataclass
class EntityMapping:
    model: Any
    datastore: str = ""
    collection: str = ""


@dataclass
class MongoOptions:
    enabled: bool = True
    uri: str = "mongodb://127.0.0.1:27017"
    database: str = "atlas"
    timeout: float = 10.0
    ping: bool = False
    auto_index: bool = True
    clusters: dict[str, ClusterOptions] = field(default_factory=dict)
    datastores: dict[str, DatastoreOptions] = field(default_factory=dict)
    entities: list[EntityMapping] = field(default_factory=list)
    map_packages: list[str] = field(default_factory=list)

    def is_enabled(self) -> bool:
        return self.enabled


def _mapping(data: Mapping[str, Any] | None, cls):
    data = data or {}
    normalized = {str(key).replace("-", "_"): value for key, value in data.items()}
    if cls is DatastoreOptions:
        return cls(**{k: normalized[k] for k in ("cluster", "database", "auto_index", "map_packages") if k in normalized})
    if cls is ClusterOptions:
        nested = {name: _mapping(value, DatastoreOptions) for name, value in (normalized.get("datastores") or {}).items()}
        normalized["datastores"] = nested
        return cls(**{k: normalized[k] for k in ("uri", "timeout", "ping", "database", "auto_index", "datastores", "map_packages") if k in normalized})
    clusters = {name: _mapping(value, ClusterOptions) for name, value in (normalized.get("clusters") or {}).items()}
    datastores = {name: _mapping(value, DatastoreOptions) for name, value in (normalized.get("datastores") or {}).items()}
    normalized["clusters"], normalized["datastores"] = clusters, datastores
    return cls(**{k: normalized[k] for k in ("enabled", "uri", "database", "timeout", "ping", "auto_index", "clusters", "datastores", "map_packages") if k in normalized})


def parse_config(data: str | bytes | Mapping[str, Any]) -> MongoOptions:
    if isinstance(data, Mapping):
        document = dict(data)
    else:
        document = yaml.safe_load(_expand(data.decode() if isinstance(data, bytes) else data)) or {}
    if "framework" in document:
        if "mongo" not in document["framework"]:
            raise ValueError("parse mongo config: framework.mongo section is missing")
        document = document["framework"]["mongo"]
    if not isinstance(document, Mapping):
        raise ValueError("parse mongo config: expected a mapping")
    return _mapping(document, MongoOptions)


def load_config(path: str | Path) -> MongoOptions:
    return parse_config(Path(path).read_text())


def _first(*values: str) -> str:
    return next((value for value in values if isinstance(value, str) and value.strip()), "")


@dataclass
class _ResolvedDatastore:
    cluster: str
    database: str
    auto_index: bool


def _resolve(options: MongoOptions) -> tuple[dict[str, ClusterOptions], dict[str, _ResolvedDatastore], str, str]:
    clusters: dict[str, ClusterOptions] = {}
    datastores: dict[str, _ResolvedDatastore] = {}
    use_default = not options.clusters or DEFAULT_CLUSTER in options.clusters
    if any(not item.cluster or item.cluster == DEFAULT_CLUSTER for item in options.datastores.values()):
        use_default = True
    if use_default:
        clusters[DEFAULT_CLUSTER] = ClusterOptions(options.uri, options.timeout, options.ping, options.database, options.auto_index)
        datastores[DEFAULT_DATASTORE] = _ResolvedDatastore(DEFAULT_CLUSTER, options.database, options.auto_index)
    default_cluster = DEFAULT_CLUSTER if use_default else ""
    default_datastore = DEFAULT_DATASTORE if use_default else ""
    for name, cluster in options.clusters.items():
        if not name.strip():
            raise ValueError("mongo cluster name cannot be empty")
        if name != DEFAULT_CLUSTER and not cluster.uri:
            raise ValueError(f"mongo cluster {name} must define uri")
        clusters[name] = cluster
        default_cluster = default_cluster or name
        cluster_auto = _bool(cluster.auto_index, options.auto_index)
        for ds_name, ds in cluster.datastores.items():
            if ds.cluster and ds.cluster != name:
                raise ValueError(f"mongo datastore {ds_name} references cluster {ds.cluster}")
            if ds_name in datastores:
                raise ValueError(f"duplicate mongo datastore name: {ds_name}")
            database = _first(ds.database, cluster.database, options.database)
            if not database:
                raise ValueError(f"mongo datastore {ds_name} must define database")
            datastores[ds_name] = _ResolvedDatastore(name, database, _bool(ds.auto_index, cluster_auto))
            default_datastore = default_datastore or ds_name
    for name, ds in options.datastores.items():
        cluster_name = ds.cluster or DEFAULT_CLUSTER
        if cluster_name not in clusters:
            raise ValueError(f"missing mongo cluster: {cluster_name}")
        if name in datastores:
            raise ValueError(f"duplicate mongo datastore name: {name}")
        cluster = clusters[cluster_name]
        database = _first(ds.database, cluster.database, options.database)
        if not database:
            raise ValueError(f"mongo datastore {name} must define database")
        inherited = _bool(cluster.auto_index, options.auto_index)
        datastores[name] = _ResolvedDatastore(cluster_name, database, _bool(ds.auto_index, inherited))
        default_datastore = default_datastore or name
    if not clusters:
        raise ValueError("mongo configuration has no clusters")
    return clusters, datastores, default_cluster, default_datastore


@dataclass(frozen=True)
class IndexKey:
    field: str
    order: int | str = 1


@dataclass
class IndexDefinition:
    name: str = ""
    keys: list[IndexKey] = field(default_factory=list)
    unique: bool = False
    sparse: bool = False
    hidden: bool = False
    expire_after_seconds: int | None = None

    def with_unique(self):
        self.unique = True
        return self

    def with_sparse(self):
        self.sparse = True
        return self

    def with_hidden(self):
        self.hidden = True
        return self

    def with_expire_after(self, seconds: int):
        if seconds < 0:
            raise ValueError("expire-after value cannot be negative")
        self.expire_after_seconds = seconds
        return self


def compound_index(name: str, *keys: IndexKey) -> IndexDefinition:
    if not keys:
        raise ValueError(f"mongo index {name!r} must define at least one key")
    return IndexDefinition(name, list(keys))


def asc(field: str) -> IndexKey: return IndexKey(field, 1)
def desc(field: str) -> IndexKey: return IndexKey(field, -1)
def text(field: str) -> IndexKey: return IndexKey(field, "text")
def hashed(field: str) -> IndexKey: return IndexKey(field, "hashed")
CompoundIndex = compound_index
Asc = asc
Desc = desc
Text = text
Hashed = hashed


def map_entity(model: Any, datastore: str = "", collection: str = "") -> EntityMapping:
    return EntityMapping(model, datastore, collection)


MapEntity = map_entity


def _entity_name(model: Any) -> str:
    return model.__name__ if isinstance(model, type) else type(model).__name__


def _entity_metadata(mapping: EntityMapping) -> tuple[str, str]:
    model = mapping.model
    instance = model() if isinstance(model, type) else model
    datastore = mapping.datastore or (instance.mongo_datastore() if hasattr(instance, "mongo_datastore") else "default")
    collection = mapping.collection or (instance.mongo_collection() if hasattr(instance, "mongo_collection") else "")
    if not collection:
        collection = getattr(instance, "__mongo_collection__", "")
    return datastore, collection


def indexes_for(model: Any) -> list[IndexDefinition]:
    instance = model() if isinstance(model, type) else model
    definitions = list(instance.mongo_indexes()) if hasattr(instance, "mongo_indexes") else []
    if is_dataclass(instance):
        for item in fields(instance):
            metadata = item.metadata.get("mongo") or item.metadata.get("index")
            if metadata:
                definition = _tagged_index(item.name, metadata)
                if definition is not None:
                    definitions.append(definition)
    grouped: dict[str, IndexDefinition] = {}
    output: list[IndexDefinition] = []
    for definition in definitions:
        if not definition.name:
            output.append(definition)
            continue
        current = grouped.get(definition.name)
        if current is None:
            grouped[definition.name] = definition
            output.append(definition)
        else:
            current.keys.extend(definition.keys)
            current.unique = current.unique or definition.unique
            current.sparse = current.sparse or definition.sparse
            current.hidden = current.hidden or definition.hidden
            if definition.expire_after_seconds is not None:
                current.expire_after_seconds = definition.expire_after_seconds
    return output


def _tagged_index(field_name: str, metadata: Any) -> IndexDefinition | None:
    if isinstance(metadata, Mapping):
        parts = [str(key) if value is True else f"{key}={value}" for key, value in metadata.items()]
    else:
        parts = [part.strip() for part in str(metadata).split(",")]
    name = ""
    order: int | str = 1
    unique = sparse = hidden = False
    expire = None
    indexed = False
    for part in parts:
        key, separator, value = part.partition("=")
        key, value = key.strip().lower(), value.strip()
        if key in {"index", "name"}:
            indexed = True
            if separator: name = value
        elif key in {"unique", "sparse", "hidden"}:
            indexed = True
            if key == "unique": unique = True
            elif key == "sparse": sparse = True
            else: hidden = True
        elif key == "order":
            indexed = True
            if value.lower() in {"", "1", "asc"}: order = 1
            elif value.lower() in {"-1", "desc"}: order = -1
            elif value.lower() in {"2d", "2dsphere", "geohaystack", "hashed", "text"}: order = value
            else: raise ValueError(f"invalid mongo index order {value!r}")
        elif key == "expire":
            indexed = True
            expire = int(value)
            if expire < 0: raise ValueError("invalid mongo index expire")
        elif key:
            raise ValueError(f"unknown mongo index option {key!r}")
    if not indexed: return None
    result = IndexDefinition(name, [IndexKey(field_name, order)], unique, sparse, hidden, expire)
    return result


class _Result:
    def __init__(self, **values): self.__dict__.update(values)


class InMemoryCollection:
    def __init__(self, name: str):
        self.name, self.documents, self.indexes = name, [], []

    def create_index(self, keys, **options):
        index = {"keys": list(keys), **options}
        if index not in self.indexes:
            self.indexes.append(index)
        return options.get("name") or str(keys)

    def insert_one(self, document: Any):
        value = _to_document(document)
        value.setdefault("_id", str(uuid.uuid4()))
        self.documents.append(copy.deepcopy(value))
        return _Result(inserted_id=value["_id"])

    def find_one(self, filter: Mapping[str, Any] | None = None, *args, **kwargs):
        value = next((doc for doc in self.documents if _matches(doc, filter or {})), None)
        return _without_discriminator(copy.deepcopy(value)) if value is not None else None

    def find(self, filter: Mapping[str, Any] | None = None, *args, **kwargs):
        return [_without_discriminator(copy.deepcopy(doc)) for doc in self.documents if _matches(doc, filter or {})]

    def update_one(self, filter: Mapping[str, Any], update: Mapping[str, Any], *args, **kwargs):
        for doc in self.documents:
            if _matches(doc, filter):
                values = _without_discriminator(update.get("$set", update))
                doc.update(values)
                return _Result(matched_count=1, modified_count=1)
        return _Result(matched_count=0, modified_count=0)

    def delete_one(self, filter: Mapping[str, Any], *args, **kwargs):
        for index, doc in enumerate(self.documents):
            if _matches(doc, filter):
                self.documents.pop(index)
                return _Result(deleted_count=1)
        return _Result(deleted_count=0)

    def count_documents(self, filter: Mapping[str, Any] | None = None):
        return len(self.find(filter))


class InMemoryDatabase:
    def __init__(self, name: str): self.name, self.collections = name, {}
    def collection(self, name: str) -> InMemoryCollection: return self.collections.setdefault(name, InMemoryCollection(name))
    def __getitem__(self, name: str): return self.collection(name)


class Registry:
    def __init__(self, clusters, datastores, default_cluster, default_datastore, entities, clients=None, databases=None):
        self.clusters, self.datastores, self.default_cluster, self.default_datastore = clusters, datastores, default_cluster, default_datastore
        self.entities, self.clients, self.databases = entities, clients or {}, databases or {}

    def client(self, name: str | None = None): return self.clients.get(name or self.default_cluster)
    def require_client(self, name: str | None = None):
        value = self.client(name)
        if value is None: raise KeyError(f"missing mongo cluster: {name or self.default_cluster}")
        return value
    def database(self, name: str | None = None):
        key = name or self.default_datastore
        if key not in self.datastores: return self.databases[self.default_datastore]
        return self.databases[key]
    def require_database(self, name: str | None = None):
        key = name or self.default_datastore
        if key not in self.databases: raise KeyError(f"missing mongo datastore: {key}")
        return self.databases[key]
    def collection(self, collection: str, datastore: str | None = None): return self.database(datastore).collection(collection) if hasattr(self.database(datastore), "collection") else self.database(datastore)[collection]
    def entity_datastore(self, model: Any) -> str:
        key = _entity_name(model)
        if key not in self.entities: raise KeyError(f"mongo entity is not registered: {key}")
        return self.entities[key].datastore
    def collection_for(self, model: Any):
        entity = self.entities.get(_entity_name(model))
        if entity is None: raise KeyError(f"mongo entity is not registered: {_entity_name(model)}")
        return self.collection(entity.collection, entity.datastore)
    def ensure_indexes(self, datastore: str, collection: str, models: Iterable[IndexDefinition]):
        target = self.collection(collection, datastore)
        for model in models:
            if not hasattr(target, "create_index"):
                continue
            options = {}
            if model.name: options["name"] = model.name
            if model.unique: options["unique"] = True
            if model.sparse: options["sparse"] = True
            if model.hidden: options["hidden"] = True
            if model.expire_after_seconds is not None:
                options["expireAfterSeconds"] = model.expire_after_seconds
            target.create_index([(key.field, key.order) for key in model.keys], **options)

    def ensure_entity_indexes(self):
        for entity in self.entities.values():
            resolved = self.datastores[entity.datastore]
            if resolved.auto_index:
                self.ensure_indexes(entity.datastore, entity.collection, indexes_for(entity.model))
    def close(self):
        for client in self.clients.values():
            if hasattr(client, "close"): client.close()


class MongoClusterRegistry:
    def __init__(self, clients: Mapping[str, Any] | None = None):
        self.clients = dict(clients or {})

    def client(self, name: str = DEFAULT_CLUSTER):
        return self.clients.get(name)

    def require_client(self, name: str = DEFAULT_CLUSTER):
        value = self.client(name)
        if value is None:
            raise KeyError(f"missing mongo cluster: {name}")
        return value


MorphiaDatastoreRegistry = Registry
NamedMorphiaDatastoreFactoryBean = InMemoryDatabase
AtlasMongoProperties = MongoOptions
AtlasMongoAutoConfiguration = Registry


def connect(options: MongoOptions) -> Registry:
    if not options.is_enabled(): raise RuntimeError("mongo integration is disabled")
    clusters, datastores, default_cluster, default_datastore = _resolve(options)
    entities = {}
    for item in options.entities:
        mapping = item if isinstance(item, EntityMapping) else EntityMapping(item)
        datastore, collection = _entity_metadata(mapping)
        if datastore not in datastores: raise ValueError(f"mongo entity {_entity_name(mapping.model)} references unknown datastore {datastore}")
        if not collection: raise ValueError(f"mongo entity {_entity_name(mapping.model)} must define collection")
        key = _entity_name(mapping.model)
        if key in entities: raise ValueError(f"duplicate mongo entity mapping: {key}")
        entities[key] = EntityMapping(mapping.model, datastore, collection)
    clients, databases = {}, {}
    try:
        from pymongo import MongoClient
    except ImportError:
        MongoClient = None
    for name, cluster in clusters.items():
        if MongoClient is None or cluster.uri.startswith("memory://"):
            clients[name] = None
        else:
            client = MongoClient(cluster.uri, serverSelectionTimeoutMS=int(cluster.timeout * 1000))
            if cluster.ping: client.admin.command("ping")
            clients[name] = client
    for name, resolved in datastores.items():
        client = clients[resolved.cluster]
        databases[name] = InMemoryDatabase(resolved.database) if client is None else client[resolved.database]
    registry = Registry(clusters, datastores, default_cluster, default_datastore, entities, clients, databases)
    registry.ensure_entity_indexes()
    return registry


def connect_config(path: str | Path, *entities: EntityMapping) -> Registry:
    options = load_config(path)
    options.entities.extend(entities)
    return connect(options)


class CRUD:
    def __init__(self, collection): self.collection = collection
    def insert(self, entity): return self.collection.insert_one(_to_document(entity))
    def find_by_id(self, identifier): return _without_discriminator(self.collection.find_one({"_id": identifier}))
    def update_by_id(self, identifier, update): return self.collection.update_one({"_id": identifier}, _without_discriminator(update))
    def delete_by_id(self, identifier): return self.collection.delete_one({"_id": identifier})
    def find(self, filter: Mapping[str, Any] | None = None, **kwargs): return [_without_discriminator(item) for item in self.collection.find(filter or {}, **kwargs)]


MongoCrudService = CRUD


def _to_document(value):
    if isinstance(value, Mapping): document = dict(value)
    elif hasattr(value, "model_dump"): document = value.model_dump(exclude_none=True)
    elif is_dataclass(value): document = {item.name: getattr(value, item.name) for item in fields(value) if getattr(value, item.name) is not None}
    else: document = dict(vars(value))
    return _without_discriminator(document)


def _without_discriminator(value):
    """Remove legacy type markers recursively without validating their values."""
    if isinstance(value, Mapping):
        return {
            key: _without_discriminator(item)
            for key, item in value.items()
            if key not in DISCRIMINATOR_FIELDS
        }
    if isinstance(value, list):
        return [_without_discriminator(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_without_discriminator(item) for item in value)
    return value


def _matches(document, filter):
    return all(document.get(key) == value for key, value in filter.items() if not key.startswith("$"))


__all__ = [
    "MongoOptions", "AtlasMongoProperties", "ClusterOptions", "DatastoreOptions", "EntityMapping", "Registry", "AtlasMongoAutoConfiguration", "MongoClusterRegistry", "MorphiaDatastoreRegistry", "NamedMorphiaDatastoreFactoryBean", "CRUD", "MongoCrudService", "DISCRIMINATOR_FIELDS",
    "parse_config", "load_config", "connect", "connect_config", "map_entity", "MapEntity", "IndexKey", "IndexDefinition",
    "compound_index", "CompoundIndex", "asc", "Asc", "desc", "Desc", "text", "Text", "hashed", "Hashed", "indexes_for",
]
