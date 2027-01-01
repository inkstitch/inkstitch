# Authors: see git history
#
# Copyright (c) 2025 Authors
# Licensed under the GNU GPL version 3.0 or later.  See the file LICENSE for details.

import json
from typing import Optional

from inkex import (BaseElement, Boolean, ShapeElement, Transform, Vector2d,
                   errormsg)

from ..i18n import _
from ..tartan.utils import get_tartan_settings
from .base import InkstitchExtension


class TransformElements(InkstitchExtension):
    '''
    This will apply transformations while also transforming fill angles.
    '''
    def __init__(self, *args, **kwargs):
        InkstitchExtension.__init__(self, *args, **kwargs)
        self.arg_parser.add_argument("--notebook")
        self.arg_parser.add_argument("-r", "--rotate", type=float, default=0, dest="rotate")
        self.arg_parser.add_argument("-f", "--flip-horizontally", type=Boolean, default=False, dest="horizontal_flip")
        self.arg_parser.add_argument("-v", "--flip-vertically", type=Boolean, default=False, dest="vertical_flip")
        self.arg_parser.add_argument("--select-all", type=Boolean, default=False, dest="select_all")

    def effect(self) -> None:
        if self.options.select_all:
            self.svg.selection.set(*[
                shape_element for shape_element in self.svg if isinstance(shape_element, ShapeElement)
            ])

        if not self.svg.selection:
            errormsg(_("Please select one or more elements."))
            return

        self.rotation_center, self.is_custom_center = self._get_rotation_center()

        self.apply_transform_to_selection()
        self.apply_fill_angle_to_nodes()

    def apply_transform_to_selection(self) -> None:
        for element in self.svg.selection:
            parent_transform = element.composed_transform() @ -element.transform
            if self.options.rotate != 0:
                self.transform_element(element, parent_transform, self._get_rotate_transform())
            if self.options.horizontal_flip:
                self.transform_element(element, parent_transform, self._get_flip_transform(-1, 1))
            if self.options.vertical_flip:
                self.transform_element(element, parent_transform, self._get_flip_transform(1, -1))

            if self.is_custom_center:
                self._update_rotation_center(element)

    def apply_fill_angle_to_nodes(self) -> None:
        for node in self.get_nodes():
            if self.options.rotate != 0:
                self.adapt_fill_angle(node, None, self.options.rotate)
            if self.options.horizontal_flip:
                self.adapt_fill_angle(node, -1)
            if self.options.vertical_flip:
                self.adapt_fill_angle(node, -1)

    def _get_rotation_center(self) -> tuple[Vector2d, bool]:
        first_node = self.svg.selection.first()
        if first_node is None:
            return Vector2d(0, 0), False

        rotation_center_x = first_node.get('inkscape:transform-center-x')
        rotation_center_y = first_node.get('inkscape:transform-center-y')

        if rotation_center_x is not None or rotation_center_y is not None:
            bbox = first_node.bounding_box()
            if bbox is not None:
                parent_transform = first_node.composed_transform() @ -first_node.transform
                offset = Vector2d(float(rotation_center_x or 0.0), -float(rotation_center_y or 0.0))
                return parent_transform.apply_to_point(bbox.center + offset), True

        bbox = self.svg.selection.bounding_box()
        return bbox.center if bbox is not None else Vector2d(0, 0), False

    def _update_rotation_center(self, element: BaseElement) -> None:
        if element.get('inkscape:transform-center-x') is None and element.get('inkscape:transform-center-y') is None:
            return

        bbox = element.bounding_box()
        if bbox is None:
            return

        parent_transform = element.composed_transform() @ -element.transform
        center_in_parent = (-parent_transform).apply_to_point(self.rotation_center)
        offset = center_in_parent - bbox.center

        element.set('inkscape:transform-center-x', str(offset.x))
        element.set('inkscape:transform-center-y', str(-offset.y))

    def _get_rotate_transform(self) -> Transform:
        center = self.rotation_center
        return Transform(f'rotate({self.options.rotate}, {center.x}, {center.y})')

    def _get_flip_transform(self, scale_x: int, scale_y: int) -> Transform:
        center = self.rotation_center
        return (
            Transform(translate=(center.x, center.y)) @
            Transform(scale=(scale_x, scale_y)) @
            Transform(translate=(-center.x, -center.y))
        )

    def transform_element(self, element: BaseElement, parent_transform: Transform, operation: Transform) -> None:
        element.transform = -parent_transform @ operation @ element.composed_transform()

    def adapt_fill_angle(self, node: ShapeElement, multiplier: Optional[int] = None, rotation: Optional[float] = None) -> None:
        if not node.style("fill", "black"):
            return

        self._apply_angle(node, "inkstitch:fill_underlay_angle", None, multiplier, rotation)
        fill_method = node.get('inkstitch:fill_method', None)
        if fill_method == "tartan_fill":
            self._rotate_tartan_pattern(node, multiplier, rotation)
        elif fill_method == "meander_fill":
            self._apply_angle(node, "inkstitch:meander_angle", "0", multiplier, rotation)
        elif fill_method == "cross_stitch":
            cross_rotation = -rotation if rotation is not None else None
            self._apply_angle(node, "inkstitch:cross_rotation", "0", multiplier, cross_rotation)
        else:
            self._apply_angle(node, "inkstitch:angle", "0", multiplier, rotation)

    def _apply_angle(self, node: ShapeElement, attrib: str, default: Optional[str], multiplier: Optional[int], rotation: Optional[float]) -> None:
        angle_string = node.get(attrib, default)
        if angle_string is None:
            return

        try:
            angle = float(angle_string)
        except ValueError:
            return

        if multiplier is not None:
            angle *= multiplier
        elif rotation is not None:
            angle -= rotation
        node.set(attrib, str(angle))

    def _rotate_tartan_pattern(self, node: ShapeElement, multiplier: Optional[int], rotation: Optional[float]) -> None:
        settings = get_tartan_settings(node)
        tartan_rotation = settings['rotate']

        if multiplier is not None:
            tartan_rotation *= multiplier
        elif rotation is not None:
            tartan_rotation += rotation
        settings['rotate'] = tartan_rotation
        node.set("inkstitch:tartan", json.dumps(settings))
