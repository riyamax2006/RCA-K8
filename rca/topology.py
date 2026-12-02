"""Online Boutique topology + infrastructure graph (services, deployments, pods, nodes)."""
import networkx as nx

SERVICES = ['frontend', 'checkoutservice', 'cartservice', 'productcatalogservice',
            'currencyservice', 'paymentservice', 'shippingservice', 'emailservice',
            'recommendationservice', 'adservice', 'redis-cart']
CALLS = ([('frontend', x) for x in ['productcatalogservice', 'currencyservice', 'cartservice',
                                    'recommendationservice', 'shippingservice', 'checkoutservice', 'adservice']]
         + [('checkoutservice', x) for x in ['cartservice', 'productcatalogservice', 'currencyservice',
                                             'shippingservice', 'emailservice', 'paymentservice']]
         + [('recommendationservice', 'productcatalogservice'), ('cartservice', 'redis-cart')])
NODES = ['worker1', 'worker2', 'worker3']

# fixed drawing positions for the dashboard (viewBox 0 0 960 540)
POS = {'frontend': (90, 230), 'adservice': (380, 40), 'recommendationservice': (380, 120),
       'cartservice': (380, 200), 'shippingservice': (380, 280), 'checkoutservice': (380, 360),
       'productcatalogservice': (700, 60), 'currencyservice': (700, 140), 'redis-cart': (700, 220),
       'emailservice': (700, 300), 'paymentservice': (700, 380),
       'worker1': (250, 490), 'worker2': (480, 490), 'worker3': (710, 490)}


def placement(rng):
    order = list(SERVICES)
    rng.shuffle(order)
    return {s: NODES[i % len(NODES)] for i, s in enumerate(order)}


def build_graph(ep, variant='full'):
    """Edges point from dependent -> dependency (the direction a failure is traced back along).
    variant 'full': svc -> dep -> pod -> node plus service calls (infrastructure-aware).
    variant 'svc_node': services and nodes only (MicroRCA-style)."""
    G = nx.DiGraph()
    for s in ep['services']:
        G.add_node('svc:' + s)
    for n in ep['nodes']:
        G.add_node('node:' + n)
    for a, b in ep['calls']:
        G.add_edge('svc:' + a, 'svc:' + b)
    for s in ep['services']:
        if variant == 'full':
            G.add_edge('svc:' + s, 'dep:' + s)
            for p in ep['pods_of'][s]:
                G.add_edge('dep:' + s, 'pod:' + p)
                G.add_edge('pod:' + p, 'node:' + ep['pod_node'][p])
        else:
            G.add_edge('svc:' + s, 'node:' + ep['svc_node'][s])
    return G
