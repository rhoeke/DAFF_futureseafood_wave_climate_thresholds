"""Memory-bounded percentiles of packed hourly data."""
import numpy as np

from .io import open_nc


def read_packed(paths, variable, time_dim, node_dim, start, stop, keep=None):
    """Read one node block from yearly files without decoding it.

    keep is an optional boolean mask over the block's nodes; only those are stored.
    Returns (packed, scale, years, nodes): packed is (kept node, time) in the source
    dtype with missing values set to 0, years is the calendar year of each step and
    nodes is the whole block's node coordinate.
    """
    keep = np.ones(stop - start, bool) if keep is None else np.asarray(keep, bool)
    sizes = []
    for path in paths:
        with open_nc(path, mask_and_scale=False) as ds:
            sizes.append(ds.sizes[time_dim])
            count = len(range(*slice(start, stop).indices(ds.sizes[node_dim])))
            if count != stop - start or count == 0:
                raise ValueError(f'Node block {start}:{stop} is outside the mesh in {path}')
    packed = None
    years = np.empty(sum(sizes), dtype='int32')
    offset = 0
    for path, size in zip(paths, sizes):
        with open_nc(path, mask_and_scale=False) as ds:
            var = ds[variable].isel({node_dim: slice(start, stop)}).transpose(time_dim, node_dim)
            if var.attrs.get('add_offset', 0) != 0:
                # Packed 0 would then not mean physical 0.
                raise ValueError(f'Nonzero add_offset is not supported: {path}')
            file_scale = float(var.attrs.get('scale_factor', 1.0))
            if packed is None:
                scale = file_scale
                packed = np.empty((int(keep.sum()), sum(sizes)), dtype=var.dtype)
                nodes = var[node_dim].load()
            elif file_scale != scale or var.dtype != packed.dtype:
                raise ValueError(f'Packing differs between yearly files: {path}')
            if not np.array_equal(var[node_dim].values, nodes.values):
                raise ValueError(f'Node coordinates differ between yearly files: {path}')
            values = var.values[:, keep]
            missing = np.isnan(values) if values.dtype.kind == 'f' else np.zeros(values.shape, bool)
            for key in ('_FillValue', 'missing_value'):
                if key in var.attrs:
                    missing |= np.isin(values, var.attrs[key])
            packed[:, offset:offset + size] = np.where(missing, values.dtype.type(0), values).T
            years[offset:offset + size] = ds[time_dim].dt.year.values
        offset += size
    return packed, scale, years, nodes


def packed_quantiles(packed, scale, quantiles, take=None, nodes_per_block=64):
    """Float64 quantiles over time, shape (quantile, node); linear interpolation."""
    out = np.empty((len(quantiles), packed.shape[0]), dtype='float64')
    for i in range(0, packed.shape[0], nodes_per_block):
        block = packed[i:i + nodes_per_block]
        if take is not None:
            block = block[:, take]
        # Same decoding as Xarray (float64 multiply), so equal hours stay exactly equal.
        values = block.astype('float64') * scale
        out[:, i:i + nodes_per_block] = np.quantile(values, quantiles, axis=1, overwrite_input=True)
    return out
