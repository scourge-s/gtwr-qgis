# -*- coding: utf-8 -*-
"""GTWR - Geographically and Temporally Weighted Regression for QGIS.

This module holds three objects:

  GtwrPlugin     - what QGIS loads / unloads when the plugin is toggled
  GtwrProvider   - registers our algorithm so it shows up in the Toolbox
  GtwrAlgorithm  - the actual computation, as a Processing algorithm

Design notes for the first version:
  * one explanatory variable only (keeps the whole chain short)
  * Gaussian fixed kernel in space times Gaussian fixed kernel in time
  * full n x n distance matrices: simple and clear, fine for teaching data
  * numpy only (ships with QGIS); no pip, no subprocess, no network calls
"""

import csv

import numpy as np
from qgis.PyQt.QtCore import QVariant
from qgis.PyQt.QtGui import QColor
from qgis.core import (
    QgsApplication,
    QgsFeature,
    QgsField,
    QgsFields,
    QgsGeometry,
    QgsGraduatedSymbolRenderer,
    QgsMarkerSymbol,
    QgsPointXY,
    QgsProcessing,
    QgsProcessingAlgorithm,
    QgsProcessingException,
    QgsProcessingLayerPostProcessorInterface,
    QgsProcessingParameterEnum,
    QgsProcessingParameterFeatureSink,
    QgsProcessingParameterFeatureSource,
    QgsProcessingParameterField,
    QgsProcessingParameterFileDestination,
    QgsProcessingParameterNumber,
    QgsProcessingProvider,
    QgsRendererRange,
    QgsWkbTypes,
)

# Enum locations differ between Qt5 / Qt6 builds. Try both, once, here.
try:
    VECTOR_POINT = QgsProcessing.SourceType.TypeVectorPoint
except AttributeError:
    VECTOR_POINT = QgsProcessing.TypeVectorPoint
try:
    FIELD_NUMERIC = QgsProcessingParameterField.DataType.Numeric
except AttributeError:
    FIELD_NUMERIC = QgsProcessingParameterField.Numeric
try:
    NUMBER_DOUBLE = QgsProcessingParameterNumber.Type.Double
except AttributeError:
    NUMBER_DOUBLE = QgsProcessingParameterNumber.Double
try:
    VARIANT_DOUBLE = QVariant.Type.Double
except AttributeError:
    VARIANT_DOUBLE = QVariant.Double


class GtwrPlugin(object):
    """Regular QGIS plugin: add our provider on load, remove it on unload."""

    def __init__(self, iface):
        self.iface = iface
        self.provider = None

    def initGui(self):
        self.provider = GtwrProvider()
        QgsApplication.processingRegistry().addProvider(self.provider)

    def unload(self):
        if self.provider is not None:
            QgsApplication.processingRegistry().removeProvider(self.provider)
            self.provider = None


class GtwrProvider(QgsProcessingProvider):
    """A provider is a folder in the Processing Toolbox."""

    def loadAlgorithms(self):
        self.addAlgorithm(GtwrAlgorithm())

    def id(self):
        return 'gtwr'

    def name(self):
        return 'GTWR'

    def longName(self):
        return 'Geographically and Temporally Weighted Regression'


class GtwrStylePostProcessor(QgsProcessingLayerPostProcessorInterface):
    """Colour the output layer by the local slope once it is loaded.

    QGIS destroys post processors unless something keeps a reference alive,
    hence the static INSTANCE used in the official examples.
    """

    INSTANCE = None

    def __init__(self, vmin, vmax):
        super().__init__()
        self.vmin = vmin
        self.vmax = vmax

    @staticmethod
    def create(vmin, vmax):
        GtwrStylePostProcessor.INSTANCE = GtwrStylePostProcessor(vmin, vmax)
        return GtwrStylePostProcessor.INSTANCE

    def postProcessLayer(self, layer, context, feedback):
        if layer is None:
            return
        colors = ['#2c7bb6', '#abd9e9', '#ffffbf', '#fdae61', '#d7191c']
        step = (self.vmax - self.vmin) / 5.0
        ranges = []
        for k in range(5):
            lo = self.vmin + k * step
            hi = self.vmax if k == 4 else self.vmin + (k + 1) * step
            symbol = QgsMarkerSymbol.createSimple({
                'name': 'circle',
                'size': '2.6',
                'outline_style': 'solid',
                'outline_color': '#444444',
                'outline_width': '0.2',
            })
            symbol.setColor(QColor(colors[k]))
            ranges.append(QgsRendererRange(lo, hi, symbol,
                                           '%.3f to %.3f' % (lo, hi)))
        renderer = QgsGraduatedSymbolRenderer('gtwr_b1', ranges)
        try:
            renderer.setMode(QgsGraduatedSymbolRenderer.Mode.Custom)
        except AttributeError:
            renderer.setMode(QgsGraduatedSymbolRenderer.Custom)
        layer.setRenderer(renderer)
        layer.triggerRepaint()


class GtwrAlgorithm(QgsProcessingAlgorithm):
    """One algorithm: point layer in, local coefficient map out."""

    INPUT = 'INPUT'
    Y_FIELD = 'Y_FIELD'
    X_FIELD = 'X_FIELD'
    T_FIELD = 'T_FIELD'
    KERNEL = 'KERNEL'
    BW_MODE = 'BW_MODE'
    HS = 'HS'
    HT = 'HT'
    OUTPUT = 'OUTPUT'
    REPORT = 'REPORT'

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFeatureSource(
            self.INPUT, 'Input point layer', [VECTOR_POINT]))
        self.addParameter(QgsProcessingParameterField(
            self.Y_FIELD, 'Dependent variable (y)',
            parentLayerParameterName=self.INPUT, type=FIELD_NUMERIC))
        self.addParameter(QgsProcessingParameterField(
            self.X_FIELD, 'Independent variable (x)',
            parentLayerParameterName=self.INPUT, type=FIELD_NUMERIC))
        self.addParameter(QgsProcessingParameterField(
            self.T_FIELD, 'Time field (numeric, e.g. year)',
            parentLayerParameterName=self.INPUT, type=FIELD_NUMERIC))
        self.addParameter(QgsProcessingParameterEnum(
            self.KERNEL, 'Kernel function', options=['Gaussian'],
            defaultValue=0))
        self.addParameter(QgsProcessingParameterEnum(
            self.BW_MODE, 'Bandwidth',
            options=['Automatic (leave-one-out CV)', 'Manual'],
            defaultValue=0))
        self.addParameter(QgsProcessingParameterNumber(
            self.HS, 'Spatial bandwidth (manual only, in CRS units)',
            type=NUMBER_DOUBLE, defaultValue=1000.0))
        self.addParameter(QgsProcessingParameterNumber(
            self.HT, 'Temporal bandwidth (manual only, in time units)',
            type=NUMBER_DOUBLE, defaultValue=1.0))
        self.addParameter(QgsProcessingParameterFeatureSink(
            self.OUTPUT, 'GTWR coefficient map'))
        self.addParameter(QgsProcessingParameterFileDestination(
            self.REPORT, 'CSV report', 'CSV files (*.csv)'))

    # ---- identity, needed by every Processing algorithm ----
    def name(self):
        return 'gtwr'

    def displayName(self):
        return 'GTWR (Geographically and Temporally Weighted Regression)'

    def group(self):
        return 'Spatial statistics'

    def groupId(self):
        return 'spatialstatistics'

    def createInstance(self):
        return GtwrAlgorithm()

    def shortHelpString(self):
        return (
            'Fits a Geographically and Temporally Weighted Regression: each '
            'point gets its own intercept and slope, estimated by weighted '
            'least squares where nearby points observed at nearby times get '
            'more weight. Weight = Gaussian spatial kernel times Gaussian '
            'temporal kernel. Bandwidths are found by leave-one-out cross '
            'validation (default) or entered by hand.\n\n'
            'Inputs: a POINT layer in a projected CRS, a numeric dependent '
            'variable, ONE numeric independent variable, and a numeric time '
            'field (for example a year).\n\n'
            'Outputs: a point layer with gtwr_b0 (intercept), gtwr_b1 '
            '(local slope), gtwr_t_b1 (approximate t value), gtwr_local_r2, '
            'gtwr_y_hat, gtwr_residual and gtwr_weight_sum, styled by the '
            'local slope; plus a CSV report.\n\n'
            'First version limits: one explanatory variable, Gaussian fixed '
            'kernel, full distance matrices. Only numpy is used.\n'
            'Reference: Fotheringham, Crespo & Yao (2015), '
            'Geographical Analysis 47(4): 431-452.'
        )

    # ---- the computation ----
    def processAlgorithm(self, parameters, context, feedback):
        source = self.parameterAsSource(parameters, self.INPUT, context)
        if source is None:
            raise QgsProcessingException('Invalid input layer')
        y_field = self.parameterAsString(parameters, self.Y_FIELD, context)
        x_field = self.parameterAsString(parameters, self.X_FIELD, context)
        t_field = self.parameterAsString(parameters, self.T_FIELD, context)
        auto = self.parameterAsEnum(parameters, self.BW_MODE, context) == 0
        hs = self.parameterAsDouble(parameters, self.HS, context)
        ht = self.parameterAsDouble(parameters, self.HT, context)

        # 1. Read the layer into plain numpy arrays.
        coords, ys, xs, ts, feats = [], [], [], [], []
        for feat in source.getFeatures():
            geom = feat.geometry()
            if geom is None or geom.isEmpty():
                continue
            try:
                y = float(feat[y_field])
                x = float(feat[x_field])
                t = float(feat[t_field])
            except (TypeError, ValueError, KeyError):
                continue  # skip NULL / non numeric rows
            pt = geom.centroid().asPoint()
            coords.append((pt.x(), pt.y()))
            ys.append(y)
            xs.append(x)
            ts.append(t)
            feats.append(feat)

        n = len(feats)
        if n < 6:
            raise QgsProcessingException('GTWR needs at least 6 valid points')
        if feedback.isCanceled():
            return {}

        P = np.array(coords, dtype=float)                # n x 2 coordinates
        Y = np.array(ys, dtype=float)                    # dependent variable
        X = np.column_stack((np.ones(n), np.array(xs)))  # design matrix [1, x]
        T = np.array(ts, dtype=float)                    # time
        DS = np.sqrt(((P[:, None, :] - P[None, :, :]) ** 2).sum(axis=2))
        DT = np.abs(T[:, None] - T[None, :])             # n x n distances

        def weights(hs_, ht_, leave_one_out=False):
            """Gaussian kernel in space multiplied by Gaussian kernel in time."""
            W = np.exp(-0.5 * (DS / hs_) ** 2) * np.exp(-0.5 * (DT / ht_) ** 2)
            if leave_one_out:
                np.fill_diagonal(W, 0.0)
            return W

        def cv_score(hs_, ht_):
            """Leave-one-out cross validation mean squared error."""
            W = weights(hs_, ht_, leave_one_out=True)
            err = 0.0
            for i in range(n):
                w = W[i]
                xtwx = X.T @ (w[:, None] * X) + np.eye(2) * 1e-10
                beta = np.linalg.solve(xtwx, X.T @ (w * Y))
                err += (Y[i] - X[i] @ beta) ** 2
            return err / n

        def band_candidates():
            off = DS[~np.eye(n, dtype=bool)]
            off = off[off > 0]
            base_s = float(np.median(off)) if off.size else 1.0
            base_s = max(base_s, 1e-6)
            span = float(T.max() - T.min())
            base_t = max(span / 4.0, 1e-6)
            return ([base_s * f for f in (0.5, 1.0, 2.0, 4.0)],
                    [base_t * f for f in (0.25, 0.5, 1.0, 2.0)])

        # 2. Pick the bandwidths: how far "nearby" reaches in space and time.
        cv_err = float('nan')
        if auto:
            hs_list, ht_list = band_candidates()
            best, total, step = None, len(hs_list) * len(ht_list), 0
            for a in hs_list:
                for c in ht_list:
                    if feedback.isCanceled():
                        return {}
                    step += 1
                    feedback.setProgress(int(40.0 * step / total))
                    score = cv_score(a, c)
                    if best is None or score < best[0]:
                        best = (score, a, c)
            cv_err, hs, ht = best
            feedback.pushInfo(
                'CV bandwidth: spatial=%.4f temporal=%.4f (CV MSE=%.4f)'
                % (hs, ht, cv_err))
        else:
            if hs <= 0 or ht <= 0:
                raise QgsProcessingException('Manual bandwidths must be > 0')
        feedback.setProgress(50)

        # 3. Weighted least squares, once per observation.
        def fit(W):
            betas = np.zeros((n, 2))
            fitted = np.zeros(n)
            std_err = np.zeros((n, 2))
            local_r2 = np.zeros(n)
            wsum = W.sum(axis=1)
            ybar_w = (W @ Y) / np.maximum(wsum, 1e-12)
            for i in range(n):
                w = W[i]
                xtwx = X.T @ (w[:, None] * X) + np.eye(2) * 1e-10
                beta = np.linalg.solve(xtwx, X.T @ (w * Y))
                betas[i] = beta
                fitted[i] = X[i] @ beta
                resid = Y - X @ beta
                # Approximate standard error of a weighted least squares fit.
                sigma2 = (w * resid ** 2).sum() / max(w.sum() - 2.0, 1.0)
                cov = np.linalg.inv(xtwx) * sigma2
                std_err[i] = np.sqrt(np.maximum(np.diag(cov), 0.0))
                ss_res = (w * resid ** 2).sum()
                ss_tot = (w * (Y - ybar_w[i]) ** 2).sum()
                local_r2[i] = 1.0 - ss_res / ss_tot if ss_tot > 1e-12 else 0.0
            return betas, fitted, std_err, local_r2, wsum

        W = weights(hs, ht)
        betas, fitted, std_err, local_r2, wsum = fit(W)
        t_vals = betas[:, 1] / np.maximum(std_err[:, 1], 1e-12)
        resid = Y - fitted
        feedback.setProgress(75)

        # 4. Write the output layer: original fields plus our new columns.
        fields = QgsFields()
        for f in source.fields():
            fields.append(f)
        for name in ('gtwr_b0', 'gtwr_b1', 'gtwr_t_b1', 'gtwr_local_r2',
                     'gtwr_y_hat', 'gtwr_residual', 'gtwr_weight_sum'):
            fields.append(QgsField(name, VARIANT_DOUBLE))
        sink, dest_id = self.parameterAsSink(
            parameters, self.OUTPUT, context, fields,
            QgsWkbTypes.Point, source.sourceCrs())
        if sink is None:
            raise QgsProcessingException('Could not create output layer')
        for i, feat in enumerate(feats):
            out = QgsFeature(fields)
            out.setAttributes(list(feat.attributes()) + [
                float(betas[i, 0]), float(betas[i, 1]), float(t_vals[i]),
                float(local_r2[i]), float(fitted[i]), float(resid[i]),
                float(wsum[i])])
            out.setGeometry(QgsGeometry.fromPointXY(
                QgsPointXY(P[i, 0], P[i, 1])))
            sink.addFeature(out)

        b1 = betas[:, 1]
        vmin, vmax = float(b1.min()), float(b1.max())
        if vmax - vmin < 1e-12:
            vmax = vmin + 1e-9
        if context.willLoadLayerOnCompletion(dest_id):
            details = context.layerToLoadOnCompletionDetails(dest_id)
            details.setPostProcessor(GtwrStylePostProcessor.create(vmin, vmax))

        # 5. CSV report: settings first, then one row per point.
        report_path = self.parameterAsFileOutput(parameters, self.REPORT, context)
        if report_path:
            with open(report_path, 'w', newline='', encoding='utf-8') as fh:
                w = csv.writer(fh)
                w.writerow(['GTWR report'])
                w.writerow(['kernel', 'gaussian fixed'])
                w.writerow(['bandwidth_mode', 'auto_cv' if auto else 'manual'])
                w.writerow(['spatial_bandwidth', '%.6f' % hs])
                w.writerow(['temporal_bandwidth', '%.6f' % ht])
                w.writerow(['cv_mse', 'None' if auto is False else '%.6f' % cv_err])
                w.writerow(['n_points', n])
                w.writerow(['b1_min', '%.6f' % vmin])
                w.writerow(['b1_max', '%.6f' % vmax])
                w.writerow(['b1_mean', '%.6f' % float(b1.mean())])
                w.writerow([])
                w.writerow(['id', 'x', 'y', 'time', 'y_obs', 'x_var',
                            'b0', 'b1', 't_b1', 'local_r2', 'y_hat',
                            'residual', 'weight_sum'])
                for i, feat in enumerate(feats):
                    w.writerow([feat.id(), '%.3f' % P[i, 0], '%.3f' % P[i, 1],
                                '%.3f' % T[i], '%.3f' % Y[i], '%.3f' % X[i, 1],
                                '%.6f' % betas[i, 0], '%.6f' % betas[i, 1],
                                '%.4f' % t_vals[i], '%.4f' % local_r2[i],
                                '%.4f' % fitted[i], '%.4f' % resid[i],
                                '%.4f' % wsum[i]])

        feedback.pushInfo('GTWR done: %d points, b1 range %.4f to %.4f'
                          % (n, vmin, vmax))
        feedback.setProgress(100)
        return {self.OUTPUT: dest_id, self.REPORT: report_path}
