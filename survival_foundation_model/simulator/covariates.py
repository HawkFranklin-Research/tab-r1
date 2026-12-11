import torch


def predictors(n, p, family, rng, device, dtype):
    """Prototype priors; graph is a local DAG, not the upstream TabICL prior."""
    z = torch.randn((n, p), generator=rng, device=device, dtype=dtype)
    if family == "blocks":
        x = 0.7 * z[:, torch.arange(p, device=device) // 4] + 0.7 * z.roll(-1, 1)
    else:
        columns = []
        for j in range(p):
            node = z[:, j]
            if j:
                node = 0.6 * node + 0.9 * columns[j // 2 if j > 1 else 0].tanh()
            columns.append(node)
        x = torch.stack(columns, dim=1)
    x[:, -2] = x[:, 0] + 0.1 * z[:, -2]
    x[:, -1] = z[:, -1]
    categorical = torch.arange(p, device=device) % 4 == 2
    categorical[-2:] = False
    x = torch.where(categorical, (x > -0.5).to(dtype) + (x > 0.5).to(dtype), x)
    return x, categorical
