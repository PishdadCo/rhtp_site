
import json
from typing import List, Union


class JSONNormalizer:
    @staticmethod
    def hex_string_to_byte_array(s: str) -> bytes:
        return bytes.fromhex(s)

    @staticmethod
    def get_key(root_key: str, my_key: str) -> str:
        return f"{root_key}.{my_key}" if root_key is not None else my_key

    def normal_json(
        self,
        obj: Union[str, List[object], dict],
        headers: Union[dict, None] = None,
    ) -> Union[str, None]:

        if obj is None:
            return None

        if isinstance(obj, str):
            try:
                data = json.loads(obj)
            except json.JSONDecodeError as exc:
                raise RuntimeError(str(exc)) from exc
        else:
            data = obj

        if isinstance(data, list):
            map_data = {"packets": data}
        elif isinstance(data, dict):
            map_data = dict(data)
        else:
            raise TypeError("Unsupported data type for JSON normalization")

        for key, val in (headers or {}).items():
            if key == "Authorization" and isinstance(val, str):
                map_data[key] = val[7:] if val.startswith("Bearer ") else val
            else:
                map_data[key] = val

        result = {}
        self.flat_map(result, None, map_data)

        output = []
        for key in sorted(result.keys(), key=lambda item: item.casefold()):
            value = result[key]

            if value is None:
                text_value = "#"
            elif isinstance(value, bool):
                text_value = "true" if value else "false"
            else:
                text_value = str(value)
                if text_value == "":
                    text_value = "#"
                else:
                    text_value = text_value.replace("#", "##")

            output.append(text_value)

        return "#".join(output)

    def flat_map(
        self,
        result: dict,
        root_key: Union[str, None],
        input_data: Union[list, dict, object],
    ) -> None:

        if isinstance(input_data, list):
            for index, element in enumerate(input_data):
                key = self.get_key(root_key, f"E{index}")
                self.flat_map(result, key, element)

        elif isinstance(input_data, dict):
            for key, value in input_data.items():
                nested_key = self.get_key(root_key, key)
                self.flat_map(result, nested_key, value)

        else:
            result[root_key] = input_data
