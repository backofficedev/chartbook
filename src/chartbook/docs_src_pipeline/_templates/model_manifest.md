| Model Name                     | {{model_name | name | cell}}                                                                     |
|--------------------------------|--------------------------------------------------------------------------------------|
| Model ID                       | [`{{pipeline_id}}:model/{{model_id}}`]({{link_to_model_docs}})                         |
| Description                    | {{model_manifest.description | cell}}                                                     |
| Tags                           | {{model_manifest.tags | join(', ') | cell}}                                                 |
| Model Path                     | `{{model_manifest.path}}`                                                            |
| Get the path                   | `chartbook path model/{{model_id}}`                                                  |
