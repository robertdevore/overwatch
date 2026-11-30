# Network topology

Open **Network topology** to inspect registered gateways, access points, equipment and enrolled sensors. Enter a registry scope to narrow the graph. Dependency lines run from upstream equipment to dependent equipment. Select a node, then select a relationship to inspect its evidence, time and endpoints. The diagram uses the dependency order to place nodes. Position is schematic.

Use **Router snapshots** to choose a configured router and a retained snapshot. The graph displays the authorized IPv4 scope, the capture time, reported gateway status and available latency and loss. Only digest-verified snapshots can be drawn. Router and registry graphs keep their own identities.

| Relationship label | Evidence |
|---|---|
| Confirmed | An operator registered a directed dependency between assets in the same authorized scope. |
| Reported | The router listed a gateway or identified an interface in the selected snapshot. |
| Inferred | A scoped IPv4 address appeared under an interface in the router's neighbor cache. Cache presence can outlast a connection. |

The registry shows revoked assets, assets with an approved observation link and assets with unverified availability. The topology projects the registry and dependency history at the selected cutoff. For enrolled sensors, the graph distinguishes recent or stale authenticated contact, pending contact evidence, and revocation. This is collector contact status. Router health derives from the selected snapshot and carries its timestamp.

The playback cutoff applies to both graphs. Registry dependency history begins when schema 10 is created. On upgrade, existing dependencies are recorded at that point. Additions and removals after that point support historical playback, and earlier views show the coverage start. Router playback uses retained snapshots at or before the cutoff. It never triggers new traffic.

```sh
./overwatch topology registry authorized-lab
./overwatch topology router floor
./overwatch topology router floor 17
```

Use the [dependency commands](correlation.md) to edit the authorized registry relationships. The projection shows up to 128 registry assets, 32 enrolled sensors and 256 edges, and marks when limits are reached. Router graphs use one bounded retained snapshot. The [loopback API](contracts.md) exposes the same evidence.
